"""Supabase-backed inventory service for the Stage 1 database."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_CEILING
from typing import Any, Iterable, Mapping, Sequence
from uuid import UUID, uuid5

from .planning import (
    DEFAULT_HOLDING_RATE,
    ZERO,
    best_eoq_candidate,
    ceil_to_pack,
    decimal_value,
    delivered_order_cost,
    eoq_raw,
    eoq_candidates,
    estimate_demand as calculate_demand,
    money,
    money_text,
    project_coverage,
    project_stockout,
    reorder_point as calculate_reorder_point,
    rounded_eoq,
    unit_price_for_quantity,
)

_IDEMPOTENCY_NAMESPACE = UUID("87da1fa1-5cb3-45bc-bc80-baf20f2658a0")


def _response_data(response: Any) -> Any:
    return getattr(response, "data", response)


def _as_date(value: date | datetime | str) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


def _positive_integer(value: Any, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{field} must be a positive integer")
    return value


def _json_safe(value: Any) -> Any:
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Mapping):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    return value


class InventoryService:
    """Constrained inventory operations backed by Supabase's Data API.

    The Supabase client is injected by trusted notebook setup and is never an
    argument to any model-facing method. Reads use one fixed public snapshot RPC;
    writes use only the validated Stage 1 RPCs.
    """

    def __init__(self, client: Any) -> None:
        self._client = client

    def _rpc(self, name: str, params: Mapping[str, Any] | None = None) -> Any:
        response = self._client.rpc(name, dict(params or {})).execute()
        return _response_data(response)

    def _snapshot(self) -> dict[str, Any]:
        data = self._rpc("inventory_snapshot")
        if not isinstance(data, dict) or not isinstance(data.get("context"), dict):
            raise RuntimeError("inventory snapshot is unavailable; initialize the demo fixture")
        return data

    @staticmethod
    def _inventory_by_sku(snapshot: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
        return {str(row["sku"]): dict(row) for row in snapshot.get("inventory", [])}

    @staticmethod
    def _options_by_sku(snapshot: Mapping[str, Any]) -> dict[str, list[dict[str, Any]]]:
        result: dict[str, list[dict[str, Any]]] = {}
        for option in snapshot.get("supplier_options", []):
            result.setdefault(str(option["sku"]), []).append(dict(option))
        return result

    @staticmethod
    def _ensure_sku(snapshot: Mapping[str, Any], sku: str) -> dict[str, Any]:
        record = InventoryService._inventory_by_sku(snapshot).get(sku)
        if record is None:
            raise ValueError(f"SKU {sku!r} is not active in the current scenario scope")
        return record

    @staticmethod
    def _ensure_offer(
        snapshot: Mapping[str, Any], sku: str, supplier_name: str
    ) -> dict[str, Any]:
        InventoryService._ensure_sku(snapshot, sku)
        for offer in InventoryService._options_by_sku(snapshot).get(sku, []):
            if str(offer["supplier_name"]).casefold() == supplier_name.casefold():
                return offer
        raise ValueError(f"{supplier_name!r} does not offer active SKU {sku!r}")

    @staticmethod
    def _sales_for_sku(snapshot: Mapping[str, Any], sku: str) -> list[dict[str, Any]]:
        InventoryService._ensure_sku(snapshot, sku)
        return [dict(row) for row in snapshot.get("sales_history", []) if row.get("sku") == sku]

    @staticmethod
    def _demand(
        snapshot: Mapping[str, Any], sku: str, excluded_sale_ids: Iterable[str] = ()
    ):
        return calculate_demand(
            sku,
            InventoryService._sales_for_sku(snapshot, sku),
            snapshot["context"]["sim_now"],
            excluded_sale_ids,
        )

    def list_inventory(self, sku: str | None = None) -> dict[str, Any]:
        """List current-scenario stock plus existing draft/sent/received orders."""
        snapshot = self._snapshot()
        rows = snapshot.get("inventory", [])
        if sku is not None:
            rows = [self._ensure_sku(snapshot, sku)]
        return {
            "scenario_key": snapshot["context"]["scenario_key"],
            "inventory": [dict(row) for row in rows],
            "existing_orders": [dict(row) for row in snapshot.get("purchase_orders", [])],
        }

    def get_sales_history(self, sku: str, days: int = 180) -> list[dict[str, Any]]:
        """Read recent daily history; missing dates are not synthesized into rows."""
        if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= 365:
            raise ValueError("days must be an integer from 1 to 365")
        snapshot = self._snapshot()
        end = _as_date(snapshot["context"]["sim_now"])
        start = end - timedelta(days=days - 1)
        return [
            row for row in self._sales_for_sku(snapshot, sku)
            if start <= _as_date(row["sale_date"]) <= end
        ]

    def get_supplier_options(self, sku: str) -> list[dict[str, Any]]:
        """Return active offers, effective scenario lead times, fees and price breaks."""
        snapshot = self._snapshot()
        self._ensure_sku(snapshot, sku)
        return self._options_by_sku(snapshot).get(sku, [])

    def get_supplier_messages(self) -> list[dict[str, Any]]:
        """Return the current scenario's supplier notes as untrusted data."""
        return [dict(row) for row in self._snapshot().get("supplier_messages", [])]

    def estimate_demand(
        self, sku: str, exclude_annotated_sale_ids: Sequence[str] = ()
    ) -> dict[str, Any]:
        """Estimate demand over 90 calendar days; exclusions must be annotated IDs."""
        snapshot = self._snapshot()
        estimate = self._demand(snapshot, sku, exclude_annotated_sale_ids)
        return {
            "sku": estimate.sku,
            "start_date": estimate.start_date.isoformat(),
            "end_date": estimate.end_date.isoformat(),
            "days": estimate.days,
            "observed_quantity": estimate.observed_quantity,
            "excluded_sale_ids": list(estimate.excluded_sale_ids),
            "average_daily_demand": format(estimate.average_daily_demand, "f"),
            "annual_demand": format(estimate.annual_demand, "f"),
            "note": "Missing/zero days remain in the 90-day denominator; an excluded daily aggregate also removes that date's ordinary sales.",
        }

    def calculate_eoq(
        self, sku: str, supplier_name: str | None = None,
        exclude_annotated_sale_ids: Sequence[str] = (),
    ) -> dict[str, Any]:
        """Evaluate EOQ by offer, optionally excluding validated annotated daily rows."""
        snapshot = self._snapshot()
        estimate = self._demand(snapshot, sku, exclude_annotated_sale_ids)
        offers = self._options_by_sku(snapshot).get(sku, [])
        if supplier_name is not None:
            offers = [o for o in offers if str(o["supplier_name"]).casefold() == supplier_name.casefold()]
            if not offers:
                raise ValueError(f"{supplier_name!r} does not offer active SKU {sku!r}")
        inventory = self._ensure_sku(snapshot, sku)
        cap_remaining = max(0, int(inventory["cumulative_cap"]) - int(inventory["cap_committed"]))
        result = []
        for offer in offers:
            best = best_eoq_candidate(estimate.annual_demand, offer)
            base_price = decimal_value(offer["unit_price"])
            annual_holding = base_price * DEFAULT_HOLDING_RATE
            fixed_cost = money(offer["order_fee"]) + money(offer["shipping_fee"])
            raw_quantity = eoq_raw(estimate.annual_demand, fixed_cost, annual_holding)
            result.append({
                "supplier_name": offer["supplier_name"],
                "annual_demand": format(estimate.annual_demand, "f"),
                "holding_rate": format(DEFAULT_HOLDING_RATE, "f"),
                "base_holding_cost_per_unit_year": money_text(annual_holding),
                "base_ordering_cost": money_text(fixed_cost),
                "formula_eoq_units": format(raw_quantity, "f"),
                "rounded_formula_eoq_units": rounded_eoq(
                    estimate.annual_demand, fixed_cost, annual_holding
                ),
                "recommended_quantity": best["quantity"],
                "unit_price": money_text(best["unit_price"]),
                "delivered_order_total": money_text(best["delivered_order_total"]),
                "annual_relevant_cost": money_text(best["annual_relevant_cost"]),
                "candidates_evaluated": [
                    {**candidate,
                     "unit_price": money_text(candidate["unit_price"]),
                     "delivered_order_total": money_text(candidate["delivered_order_total"]),
                     "annual_relevant_cost": money_text(candidate["annual_relevant_cost"])}
                    for candidate in eoq_candidates(estimate.annual_demand, offer)
                ],
                "cap_remaining": cap_remaining,
            })
        return {
            "sku": sku,
            "excluded_sale_ids": list(estimate.excluded_sale_ids),
            "demand_window_days": estimate.days,
            "daily_aggregate_exclusion_note": (
                "Excluding an annotated daily aggregate removes its ordinary sales too; "
                "the 90-calendar-day denominator is unchanged."
            ),
            "offers": result,
        }

    def reorder_point(self, sku: str, supplier_name: str | None = None) -> dict[str, Any]:
        """Return reorder points by supplier using effective scenario lead times."""
        snapshot = self._snapshot()
        inventory = self._ensure_sku(snapshot, sku)
        demand = self._demand(snapshot, sku).average_daily_demand
        offers = self._options_by_sku(snapshot).get(sku, [])
        if supplier_name is not None:
            offers = [o for o in offers if str(o["supplier_name"]).casefold() == supplier_name.casefold()]
            if not offers:
                raise ValueError(f"{supplier_name!r} does not offer active SKU {sku!r}")
        today = _as_date(snapshot["context"]["sim_now"])
        due_today = sum(
            int(line.get("quantity", 0))
            for order in snapshot.get("sent_orders", [])
            if order.get("due_at") and _as_date(str(order["due_at"])) <= today
            for line in order.get("lines", []) if str(line.get("sku")) == sku
        )
        available_now = int(inventory["on_hand"]) + due_today
        return {
            "sku": sku,
            "daily_demand": format(demand, "f"),
            "on_hand": inventory["on_hand"],
            "on_order": due_today,
            "inventory_position": available_now,
            "suppliers": [
                {
                    "supplier_name": offer["supplier_name"],
                    "effective_lead_time_days": offer["effective_lead_time_days"],
                    "reorder_point": format(calculate_reorder_point(
                        demand, int(offer["effective_lead_time_days"]), int(inventory["safety_stock"])
                    ), "f"),
                    "below_reorder_point": Decimal(available_now) < calculate_reorder_point(
                        demand, int(offer["effective_lead_time_days"]), int(inventory["safety_stock"])
                    ),
                }
                for offer in offers
            ],
        }

    def predict_stockout(self, sku: str) -> dict[str, Any]:
        """Project 366 days and include sent-order receipts at the start of due dates."""
        snapshot = self._snapshot()
        inventory = self._ensure_sku(snapshot, sku)
        estimate = self._demand(snapshot, sku)
        context = snapshot["context"]
        projected = project_stockout(
            int(inventory["on_hand"]), estimate.average_daily_demand,
            context["sim_now"], snapshot.get("sent_orders", []), sku,
        )
        return {
            "sku": sku,
            "projected_stockout_date": projected.isoformat() if projected else None,
            "horizon_days": 366,
            "daily_demand": format(estimate.average_daily_demand, "f"),
            "sent_order_receipts_included": True,
        }

    def _validated_lines(
        self, snapshot: Mapping[str, Any], supplier_name: str,
        lines: Sequence[Mapping[str, Any]],
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        if not lines:
            raise ValueError("an order must contain at least one line")
        normalized: list[dict[str, Any]] = []
        supplier: dict[str, Any] | None = None
        seen: set[str] = set()
        for raw in lines:
            sku = str(raw.get("sku", ""))
            if sku in seen:
                raise ValueError("duplicate SKU lines are not allowed")
            seen.add(sku)
            quantity = _positive_integer(raw.get("quantity"), "quantity")
            offer = self._ensure_offer(snapshot, sku, supplier_name)
            if quantity < int(offer["moq"]) or quantity % int(offer["pack_size"]):
                raise ValueError("quantity violates supplier MOQ or pack size")
            inventory = self._ensure_sku(snapshot, sku)
            cap_remaining = int(inventory["cumulative_cap"]) - int(inventory["cap_committed"])
            already_in_request = sum(int(item["quantity"]) for item in normalized if item["sku"] == sku)
            if quantity + already_in_request > cap_remaining:
                raise ValueError("quantity exceeds the trusted cumulative SKU cap")
            if supplier is not None and supplier["supplier_id"] != offer["supplier_id"]:
                raise ValueError("one purchase order may use only one supplier")
            supplier = offer
            normalized.append({
                "sku": sku,
                "product_id": int(offer["product_id"]),
                "quantity": quantity,
                "unit_price": unit_price_for_quantity(
                    offer["unit_price"], offer["price_breaks"], quantity
                ),
                "price_breaks": offer["price_breaks"],
            })
        assert supplier is not None
        return supplier, normalized

    def order_total_cost(
        self, supplier_name: str, lines: Sequence[Mapping[str, Any]]
    ) -> dict[str, Any]:
        """Calculate SQL-equivalent delivered cost, with one fee/shipping per order."""
        snapshot = self._snapshot()
        supplier, normalized = self._validated_lines(snapshot, supplier_name, lines)
        totals = delivered_order_cost(supplier, [
            (int(line["quantity"]), line["unit_price"], line["price_breaks"])
            for line in normalized
        ])
        return {
            "supplier_name": supplier["supplier_name"],
            "lines": [{
                "sku": line["sku"], "quantity": line["quantity"],
                "unit_price": money_text(line["unit_price"]),
                "line_total": money_text(Decimal(line["quantity"]) * line["unit_price"]),
            } for line in normalized],
            **{key: money_text(value) for key, value in totals.items()},
            "currency": snapshot["context"]["currency"],
        }

    @staticmethod
    def _order_cost_for_records(
        supplier_name: str, records: Sequence[dict[str, Any]],
        offer_by_sku: Mapping[str, Mapping[str, Any]],
    ) -> dict[str, Decimal]:
        if not records:
            return {"merchandise": ZERO, "order_fee": ZERO, "shipping_fee": ZERO, "total": ZERO}
        supplier = offer_by_sku[records[0]["sku"]]
        return delivered_order_cost(supplier, [
            (int(record["quantity"]), offer_by_sku[record["sku"]]["unit_price"],
             offer_by_sku[record["sku"]]["price_breaks"])
            for record in records
        ])

    def plan_orders(
        self,
        exclude_annotated_sales: Sequence[Mapping[str, str]] = (),
        only_skus: Sequence[str] | None = None,
    ) -> dict[str, Any]:
        """Build an urgency-first, deadline-aware supplier-batched plan.

        This is an explainable heuristic, not a global optimum. Quantities target
        remaining scenario days plus safety stock, then respect packs, MOQs, trusted
        caps, supplier terms, and the database's current shared budget.
        """
        snapshot = self._snapshot()
        context = snapshot["context"]
        inventory_by_sku = self._inventory_by_sku(snapshot)
        options_by_sku = self._options_by_sku(snapshot)
        if only_skus is None:
            skus = list(inventory_by_sku)
        else:
            skus = list(dict.fromkeys(only_skus))
            outside = [sku for sku in skus if sku not in inventory_by_sku]
            if outside:
                raise ValueError(f"SKUs outside current scenario scope: {outside}")
        exclusions: dict[str, list[str]] = {}
        for item in exclude_annotated_sales:
            sku = str(item.get("sku", ""))
            sale_id = str(item.get("sale_id", ""))
            exclusions.setdefault(sku, []).append(sale_id)

        today = _as_date(context["sim_now"])
        deadline = _as_date(context["deadline"])
        days_left = max(1, (deadline - today).days + 1)
        sent_orders = snapshot.get("sent_orders", [])
        needs: list[dict[str, Any]] = []
        coverage_warnings: list[str] = []
        for sku in skus:
            inventory = inventory_by_sku[sku]
            estimate = self._demand(snapshot, sku, exclusions.get(sku, []))
            if estimate.average_daily_demand == ZERO:
                continue
            stockout = project_stockout(
                int(inventory["on_hand"]), estimate.average_daily_demand,
                context["sim_now"], sent_orders, sku,
            )
            if stockout is None or stockout > deadline:
                continue
            target = estimate.average_daily_demand * Decimal(days_left) + Decimal(int(inventory["safety_stock"]))
            orders_due_by_deadline = sum(
                int(line.get("quantity", 0))
                for order in sent_orders
                if order.get("due_at") and _as_date(str(order["due_at"])) <= deadline
                for line in order.get("lines", []) if str(line.get("sku")) == sku
            )
            available_by_deadline = Decimal(int(inventory["on_hand"]) + orders_due_by_deadline)
            needed = max(0, int((target - available_by_deadline).to_integral_value(
                rounding=ROUND_CEILING
            )))
            coverage = project_coverage(
                int(inventory["on_hand"]), estimate.average_daily_demand,
                context["sim_now"], sent_orders, sku, deadline,
            )
            if coverage["unmet_demand"] > ZERO:
                gap = coverage["first_unmet_date"].isoformat()
                coverage_warnings.append(
                    f"{sku}: existing receipts leave {coverage['unmet_demand']:,} units of unmet demand "
                    f"through the deadline, beginning {gap}."
                )
            if not needed:
                continue
            cap_remaining = max(0, int(inventory["cumulative_cap"]) - int(inventory["cap_committed"]))
            if cap_remaining <= 0:
                needs.append({"sku": sku, "stockout_date": stockout, "quantity": 0,
                              "reason": "trusted cumulative SKU cap is exhausted"})
                continue
            candidates: list[dict[str, Any]] = []
            for offer in options_by_sku.get(sku, []):
                pack = int(offer["pack_size"])
                min_qty = int(offer["moq"])
                q = ceil_to_pack(needed, pack, min_qty)
                if q > cap_remaining:
                    q = (cap_remaining // pack) * pack
                if q < min_qty:
                    continue
                price = unit_price_for_quantity(offer["unit_price"], offer["price_breaks"], q)
                merchandise = money(Decimal(q) * price)
                shipping = ZERO if merchandise >= decimal_value(offer["free_shipping_threshold"]) else money(offer["shipping_fee"])
                delivered = money(merchandise + money(offer["order_fee"]) + shipping)
                due = today + timedelta(days=int(offer["effective_lead_time_days"]))
                candidates.append({
                    "offer": offer, "quantity": q, "unit_price": price,
                    "delivered_estimate": delivered,
                    "delivery_gap": due > stockout,
                    "due_date": due,
                })
            if not candidates:
                needs.append({"sku": sku, "stockout_date": stockout, "quantity": 0,
                              "reason": "no supplier offer fits the trusted remaining SKU cap"})
                continue
            feasible = [x for x in candidates if money(Decimal(x["quantity"]) * x["unit_price"])
                        >= decimal_value(x["offer"]["minimum_order_amount"])]
            if feasible:
                candidates = feasible
            selected = min(candidates, key=lambda x: (
                x["delivery_gap"], x["delivered_estimate"],
                int(x["offer"]["effective_lead_time_days"]), str(x["offer"]["supplier_name"]),
            ))
            offer = selected["offer"]
            needs.append({
                "sku": sku,"quantity": selected["quantity"],
                "supplier_name": offer["supplier_name"],
                "supplier_id": offer["supplier_id"],
                "effective_lead_time_days": offer["effective_lead_time_days"],
                "supplier_master_lead_time_days": offer["lead_time_days"],
                "delivery_gap": selected["delivery_gap"],
                "stockout_date": stockout.isoformat(),
                "due_date": selected["due_date"].isoformat(),
                "unit_price": selected["unit_price"],
                "priority_date": stockout,
                "reason": "stockout is projected before the scenario deadline",
            })

        selected_lines = [item for item in needs if item.get("quantity", 0) > 0]
        selected_lines.sort(key=lambda item: (item["priority_date"], item["sku"]))
        offer_by_sku = {
            sku: next(o for o in options_by_sku[sku] if o["supplier_id"] == line["supplier_id"])
            for line in selected_lines for sku in [line["sku"]]
        }

        def group_lines() -> dict[str, list[dict[str, Any]]]:
            groups: dict[str, list[dict[str, Any]]] = {}
            for line in selected_lines:
                groups.setdefault(str(line["supplier_name"]), []).append(line)
            return groups

        def all_costs() -> tuple[dict[str, dict[str, Decimal]], Decimal]:
            costs: dict[str, dict[str, Decimal]] = {}
            total = ZERO
            for supplier_name, records in group_lines().items():
                try:
                    cost = self._order_cost_for_records(supplier_name, records, offer_by_sku)
                except ValueError:
                    cost = {"merchandise": ZERO, "order_fee": ZERO,
                            "shipping_fee": ZERO, "total": Decimal("Infinity")}
                costs[supplier_name] = cost
                total += cost["total"]
            return costs, total

        costs, total = all_costs()
        remaining_budget = decimal_value(context["budget_remaining"])
        budget_adjustments: list[str] = []
        # Remove/reduce the least urgent lines first, one supplier pack at a time.
        while total > remaining_budget and selected_lines:
            changed = False
            for line in reversed(selected_lines):
                offer = offer_by_sku[line["sku"]]
                pack, minimum = int(offer["pack_size"]), int(offer["moq"])
                old_quantity = int(line["quantity"])
                new_quantity = old_quantity - pack
                if new_quantity >= minimum:
                    line["quantity"] = new_quantity
                    trial_costs, trial_total = all_costs()
                    if trial_total < total:
                        total, costs, changed = trial_total, trial_costs, True
                        budget_adjustments.append(f"Reduced {line['sku']} by one {pack}-unit pack to fit the shared budget.")
                        break
                    line["quantity"] = old_quantity
                else:
                    selected_lines.remove(line)
                    trial_costs, trial_total = all_costs()
                    if trial_total < total:
                        total, costs, changed = trial_total, trial_costs, True
                        budget_adjustments.append(f"Removed {line['sku']} because its MOQ could not fit the shared budget.")
                        break
                    selected_lines.append(line)
                    selected_lines.sort(key=lambda item: (item["priority_date"], item["sku"]))
            if not changed:
                # If a supplier's minimum makes a partial basket invalid, discard that
                # least-urgent supplier basket as a single feasible unit.
                groups = group_lines()
                if not groups:
                    break
                supplier_to_drop = max(groups, key=lambda name: max(
                    (line["priority_date"], line["sku"]) for line in groups[name]
                ))
                dropped = groups[supplier_to_drop]
                selected_lines = [line for line in selected_lines if line not in dropped]
                budget_adjustments.append(
                    f"Removed the {supplier_to_drop} basket because no further pack reduction fit the shared budget."
                )
                costs, total = all_costs()

        costs, total = all_costs()
        output_orders = []
        for supplier_name, lines_for_supplier in sorted(group_lines().items()):
            cost = costs[supplier_name]
            first_offer = offer_by_sku[lines_for_supplier[0]["sku"]]
            output_orders.append({
                "supplier_name": supplier_name,
                "lines": [{
                    "sku": line["sku"],"quantity": line["quantity"],
                    "unit_price": money_text(unit_price_for_quantity(
                        offer_by_sku[line["sku"]]["unit_price"],
                        offer_by_sku[line["sku"]]["price_breaks"],
                        int(line["quantity"]),
                    )),
                    "stockout_date": line["stockout_date"],
                    "delivery_gap": line["delivery_gap"],
                    "effective_lead_time_days": line["effective_lead_time_days"],
                } for line in lines_for_supplier],
                "merchandise": money_text(cost["merchandise"]),
                "order_fee": money_text(cost["order_fee"]),
                "shipping_fee": money_text(cost["shipping_fee"]),
                "total": money_text(cost["total"]),
                "currency": context["currency"],
            })
        planned_receipts = list(sent_orders)
        for line in selected_lines:
            planned_receipts.append({
                "due_at": line["due_date"],
                "lines": [{"sku": line["sku"], "quantity": line["quantity"]}],
            })
        for sku in skus:
            inventory = inventory_by_sku[sku]
            estimate = self._demand(snapshot, sku, exclusions.get(sku, []))
            if estimate.average_daily_demand == ZERO:
                continue
            projected = project_coverage(
                int(inventory["on_hand"]), estimate.average_daily_demand,
                context["sim_now"], planned_receipts, sku, deadline,
            )
            if projected["unmet_demand"] > ZERO:
                coverage_warnings.append(
                    f"{sku}: the planned quantity and arrivals do not cover all demand through the deadline; "
                    f"projected unmet demand is {projected['unmet_demand']:,} units."
                )
        unavoidable = [
            {"sku": item["sku"], "stockout_date": item["stockout_date"],
             "reason": item.get("reason", "")}
            for item in needs if item.get("delivery_gap") or item.get("quantity", 0) == 0
        ]
        remaining = money(max(ZERO, remaining_budget - total))
        return {
            "scenario_key": context["scenario_key"],
            "considered_skus": list(skus),
            "as_of": str(context["sim_now"]),"deadline": str(context["deadline"]),
            "existing_orders": [dict(row) for row in snapshot.get("purchase_orders", [])],
            "budget_remaining_before_plan": money_text(remaining_budget),
            "planned_total": money_text(total),
            "budget_remaining_after_plan": money_text(remaining),
            "orders": output_orders,
            "budget_adjustments": budget_adjustments,
            "coverage_warnings": coverage_warnings,
            "inevitable_delivery_gaps_or_unplanned_stockouts": unavoidable,
            "heuristic": "Earliest projected stockout first; choose supplier using the scenario lead-time override, delivery-gap risk and delivered cost; group by supplier; reduce least-urgent lines by whole packs. This is not a global optimum.",
        }

    def create_purchase_order(
        self, supplier_name: str, lines: Sequence[Mapping[str, Any]]
    ) -> dict[str, Any]:
        """Create a SQL-priced, budget/cap-reserving draft through the validated RPC."""
        snapshot = self._snapshot()
        supplier, normalized = self._validated_lines(snapshot, supplier_name, lines)
        payload_lines = sorted(
            ({"product_id": line["product_id"], "quantity": line["quantity"]} for line in normalized),
            key=lambda line: line["product_id"],
        )
        context = snapshot["context"]
        # One stable key per run/scenario/supplier: a changed payload conflicts in SQL
        # instead of quietly becoming a second order under a new key.
        key = uuid5(
            _IDEMPOTENCY_NAMESPACE,
            f"{context['run_id']}:{context['scenario_key']}:{supplier['supplier_id']}",
        )
        data = self._rpc("inventory_create_draft", {
            "p_supplier_id": int(supplier["supplier_id"]),
            "p_lines": payload_lines,
            "p_idempotency_key": str(key),
        })
        if not isinstance(data, dict):
            raise RuntimeError("draft RPC returned an unexpected response")
        return dict(data)

    def send_purchase_order(self, purchase_order_id: int) -> dict[str, Any]:
        """Send a draft through the idempotent simulated-send RPC."""
        if isinstance(purchase_order_id, bool) or not isinstance(purchase_order_id, int) or purchase_order_id <= 0:
            raise ValueError("purchase_order_id must be a positive integer")
        context = self._snapshot()["context"]
        key = uuid5(_IDEMPOTENCY_NAMESPACE, f"{context['run_id']}:send:{purchase_order_id}")
        data = self._rpc("inventory_send_draft", {
            "p_purchase_order_id": purchase_order_id,
            "p_idempotency_key": str(key),
        })
        if not isinstance(data, dict):
            raise RuntimeError("send RPC returned an unexpected response")
        return dict(data)

    def cancel_purchase_order(self, purchase_order_id: int) -> dict[str, Any]:
        """Cancel one current-run draft or sent order through its narrow RPC."""
        if isinstance(purchase_order_id, bool) or not isinstance(purchase_order_id, int) or purchase_order_id <= 0:
            raise ValueError("purchase_order_id must be a positive integer")
        data = self._rpc("inventory_cancel_order", {"p_purchase_order_id": purchase_order_id})
        if not isinstance(data, dict):
            raise RuntimeError("cancel RPC returned an unexpected response")
        return dict(data)

    def log_decision(self, decision: Mapping[str, Any]) -> int:
        """Store a JSON-object decision through the validated decision RPC."""
        if not isinstance(decision, Mapping) or not decision:
            raise ValueError("decision must be a nonempty object")
        scenario_key = str(self._snapshot()["context"]["scenario_key"])
        result = self._rpc("inventory_record_agent_decision", {
            "p_scenario_key": scenario_key,
            "p_decision": _json_safe(dict(decision)),
        })
        if isinstance(result, list) and len(result) == 1:
            result = result[0]
        if isinstance(result, bool) or not isinstance(result, int):
            raise RuntimeError("decision RPC returned an unexpected identifier")
        return result
