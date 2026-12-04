"""Pure Decimal arithmetic for the inventory-agent exercise."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_CEILING, ROUND_HALF_UP
from typing import Iterable, Mapping, Sequence

ZERO = Decimal("0")
ONE = Decimal("1")
MONEY = Decimal("0.01")
DEFAULT_HOLDING_RATE = Decimal("0.25")
SALES_WINDOW_DAYS = 90
ANNUALIZATION_DAYS = 365
STOCKOUT_HORIZON_DAYS = 366


def decimal_value(value: Decimal | int | str | float) -> Decimal:
    """Convert JSON/database numerics via their text form, never doing float math."""
    if isinstance(value, Decimal):
        return value
    if isinstance(value, bool):
        raise TypeError("boolean values are not numeric inventory inputs")
    if isinstance(value, (int, str, float)):
        return Decimal(str(value))
    raise TypeError(f"unsupported numeric value: {type(value).__name__}")


def money(value: Decimal | int | str | float) -> Decimal:
    return decimal_value(value).quantize(MONEY, rounding=ROUND_HALF_UP)


def money_text(value: Decimal | int | str | float) -> str:
    return f"{money(value):.2f}"


def _as_date(value: date | datetime | str) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


def ceil_to_pack(quantity: Decimal | int, pack_size: int, moq: int = 1) -> int:
    """Round a positive requested quantity up to an offer's feasible pack/MOQ."""
    if isinstance(pack_size, bool) or pack_size <= 0:
        raise ValueError("pack size must be a positive integer")
    if isinstance(moq, bool) or moq <= 0 or moq % pack_size:
        raise ValueError("MOQ must be positive and divisible by pack size")
    qty = decimal_value(quantity)
    if qty <= ZERO:
        return 0
    integer_qty = int(qty.to_integral_value(rounding=ROUND_CEILING))
    feasible_base = max(integer_qty, moq)
    return ((feasible_base + pack_size - 1) // pack_size) * pack_size


def eoq_raw(
    annual_demand: Decimal | int | str | float,
    ordering_cost: Decimal | int | str | float,
    annual_holding_cost_per_unit: Decimal | int | str | float,
) -> Decimal:
    """Return sqrt(2DS/H); zero demand or zero ordering cost gives zero."""
    demand = decimal_value(annual_demand)
    setup = decimal_value(ordering_cost)
    holding = decimal_value(annual_holding_cost_per_unit)
    if min(demand, setup, holding) < ZERO:
        raise ValueError("EOQ inputs must be nonnegative")
    if demand == ZERO or setup == ZERO:
        return ZERO
    if holding == ZERO:
        raise ValueError("holding cost must be positive when demand and ordering cost are positive")
    return (Decimal(2) * demand * setup / holding).sqrt()


def rounded_eoq(
    annual_demand: Decimal | int | str | float,
    ordering_cost: Decimal | int | str | float,
    annual_holding_cost_per_unit: Decimal | int | str | float,
) -> int:
    return int(eoq_raw(annual_demand, ordering_cost, annual_holding_cost_per_unit).quantize(
        ONE, rounding=ROUND_HALF_UP
    ))


@dataclass(frozen=True)
class DemandEstimate:
    sku: str
    start_date: date
    end_date: date
    days: int
    observed_quantity: int
    excluded_sale_ids: tuple[str, ...]
    average_daily_demand: Decimal
    annual_demand: Decimal


def estimate_demand(
    sku: str,
    sales: Sequence[Mapping[str, object]],
    as_of: date | datetime | str,
    excluded_sale_ids: Iterable[str] = (),
    window_days: int = SALES_WINDOW_DAYS,
) -> DemandEstimate:
    """Average calendar-day sales, retaining zero/missing days in the denominator.

    A sale ID is the Stage 1 `(product_id, sale_date)` key represented as the
    ISO sale date. Only rows for this SKU, in-window, with an annotation may be
    excluded. Removing a daily aggregate also removes ordinary sales on that
    date; the denominator intentionally remains the full 90 days.
    """
    if window_days != SALES_WINDOW_DAYS:
        raise ValueError("Stage 2 demand estimates use a fixed 90-calendar-day window")
    end_date = _as_date(as_of)
    start_date = end_date - timedelta(days=window_days - 1)
    by_sale_id: dict[str, Mapping[str, object]] = {}
    for row in sales:
        row_sku = str(row.get("sku", sku))
        sale_date = _as_date(row.get("sale_date", row.get("sale_id", "")))
        if row_sku != sku:
            continue
        if start_date <= sale_date <= end_date:
            by_sale_id[sale_date.isoformat()] = row

    excluded = tuple(sorted(set(str(sale_id) for sale_id in excluded_sale_ids)))
    for sale_id in excluded:
        try:
            sale_date = date.fromisoformat(sale_id)
        except ValueError as exc:
            raise ValueError(f"sale id must be an ISO date: {sale_id}") from exc
        row = by_sale_id.get(sale_id)
        if not (start_date <= sale_date <= end_date) or row is None:
            raise ValueError("only in-window sale IDs for the requested SKU may be excluded")
        if not row.get("annotation"):
            raise ValueError("only annotated sales may be excluded")

    observed = sum(
        int(row.get("quantity", 0)) + int(row.get("unmet_quantity", 0))
        for key, row in by_sale_id.items() if key not in excluded
    )
    avg = Decimal(observed) / Decimal(window_days)
    return DemandEstimate(
        sku=sku,
        start_date=start_date,
        end_date=end_date,
        days=window_days,
        observed_quantity=observed,
        excluded_sale_ids=excluded,
        average_daily_demand=avg,
        annual_demand=avg * Decimal(ANNUALIZATION_DAYS),
    )


def reorder_point(
    daily_demand: Decimal | int | str | float,
    lead_time_days: int,
    safety_stock: int,
) -> Decimal:
    demand = decimal_value(daily_demand)
    if demand < ZERO or lead_time_days < 0 or safety_stock < 0:
        raise ValueError("demand, lead time, and safety stock must be nonnegative")
    return demand * Decimal(lead_time_days) + Decimal(safety_stock)


def project_stockout(
    on_hand: int,
    daily_demand: Decimal | int | str | float,
    as_of: date | datetime | str,
    sent_orders: Sequence[Mapping[str, object]],
    sku: str,
    horizon_days: int = STOCKOUT_HORIZON_DAYS,
) -> date | None:
    """Project daily demand and add sent-order quantities at each due day's start."""
    demand = decimal_value(daily_demand)
    if on_hand < 0 or demand < ZERO or horizon_days != STOCKOUT_HORIZON_DAYS:
        raise ValueError("invalid stockout inputs")
    start = _as_date(as_of)
    if demand == ZERO:
        return None
    receipts: dict[date, int] = {}
    for order in sent_orders:
        due_at = order.get("due_at")
        if not due_at:
            continue
        due_date = max(_as_date(str(due_at)), start)
        for line in order.get("lines", []):  # type: ignore[union-attr]
            if str(line.get("sku")) == sku:  # type: ignore[union-attr]
                receipts[due_date] = receipts.get(due_date, 0) + int(line.get("quantity", 0))  # type: ignore[union-attr]
    stock = Decimal(on_hand)
    for offset in range(horizon_days):
        day = start + timedelta(days=offset)
        stock += Decimal(receipts.get(day, 0))
        if stock <= ZERO:
            return day
        stock -= demand
    return None


def project_coverage(
    on_hand: int,
    daily_demand: Decimal | int | str | float,
    as_of: date | datetime | str,
    sent_orders: Sequence[Mapping[str, object]],
    sku: str,
    through: date | datetime | str,
) -> dict[str, object]:
    """Project available stock by day; future receipts count only on due date."""
    demand = decimal_value(daily_demand)
    start, end = _as_date(as_of), _as_date(through)
    if on_hand < 0 or demand < ZERO or end < start or (end - start).days > 366:
        raise ValueError("invalid coverage projection inputs")
    receipts: dict[date, int] = {}
    for order in sent_orders:
        due_at = order.get("due_at")
        if not due_at:
            continue
        due_date = max(_as_date(str(due_at)), start)
        for line in order.get("lines", []):  # type: ignore[union-attr]
            if str(line.get("sku")) == sku:  # type: ignore[union-attr]
                receipts[due_date] = receipts.get(due_date, 0) + int(line.get("quantity", 0))  # type: ignore[union-attr]
    stock = Decimal(on_hand)
    unmet = ZERO
    first_unmet: date | None = None
    day = start
    while day <= end:
        stock += Decimal(receipts.get(day, 0))
        sold = min(stock, demand)
        missed = demand - sold
        if missed > ZERO:
            first_unmet = first_unmet or day
            unmet += missed
        stock -= sold
        day += timedelta(days=1)
    return {
        "ending_on_hand": stock,
        "unmet_demand": unmet,
        "first_unmet_date": first_unmet,
    }


def unit_price_for_quantity(
    base_price: Decimal | int | str | float,
    price_breaks: Sequence[Mapping[str, object]],
    quantity: int,
) -> Decimal:
    if quantity <= 0:
        raise ValueError("quantity must be a positive integer")
    price = decimal_value(base_price)
    if price < ZERO:
        raise ValueError("price must be nonnegative")
    for price_break in sorted(price_breaks, key=lambda item: int(item["min_quantity"]), reverse=True):
        if quantity >= int(price_break["min_quantity"]):
            return money(price_break["unit_price"])
    return money(price)


def delivered_order_cost(
    supplier: Mapping[str, object],
    lines: Sequence[tuple[int, Decimal | int | str | float, Sequence[Mapping[str, object]]]],
) -> dict[str, Decimal]:
    """Calculate one supplier basket with one order fee and one shipping fee."""
    if not lines:
        raise ValueError("an order must contain at least one line")
    merchandise = ZERO
    for quantity, base_price, breaks in lines:
        if isinstance(quantity, bool) or quantity <= 0:
            raise ValueError("quantities must be positive integers")
        price = unit_price_for_quantity(base_price, breaks, quantity)
        merchandise += Decimal(quantity) * price
    merchandise = money(merchandise)
    minimum = decimal_value(supplier.get("minimum_order_amount", 0))
    if merchandise < minimum:
        raise ValueError("supplier minimum merchandise amount not met")
    order_fee = money(supplier.get("order_fee", 0))
    free_shipping = decimal_value(supplier.get("free_shipping_threshold", 0))
    shipping_fee = ZERO if merchandise >= free_shipping else money(supplier.get("shipping_fee", 0))
    return {
        "merchandise": merchandise,
        "order_fee": order_fee,
        "shipping_fee": shipping_fee,
        "total": money(merchandise + order_fee + shipping_fee),
    }


def eoq_candidates(
    annual_demand: Decimal,
    offer: Mapping[str, object],
    holding_rate: Decimal = DEFAULT_HOLDING_RATE,
) -> list[dict[str, object]]:
    """Evaluate EOQ, discount, shipping, and supplier-minimum thresholds."""
    if not ZERO <= holding_rate <= ONE:
        raise ValueError("holding rate must be between zero and one")
    pack_size = int(offer["pack_size"])
    moq = int(offer["moq"])
    breaks = offer.get("price_breaks", [])
    if not isinstance(breaks, Sequence):
        raise ValueError("price breaks must be a sequence")
    base_price = decimal_value(offer["unit_price"])
    fee = decimal_value(offer.get("order_fee", 0))
    shipping = decimal_value(offer.get("shipping_fee", 0))
    free_threshold = decimal_value(offer.get("free_shipping_threshold", 0))
    min_amount = decimal_value(offer.get("minimum_order_amount", 0))
    if annual_demand == ZERO:
        return [{
            "quantity": 0,
            "unit_price": money(base_price),
            "delivered_order_total": ZERO,
            "annual_relevant_cost": ZERO,
        }]
    candidates: set[int] = {ceil_to_pack(moq, pack_size, moq)}

    def add_eoq(price: Decimal, fixed_cost: Decimal) -> None:
        h = price * holding_rate
        q = rounded_eoq(annual_demand, fixed_cost, h) if annual_demand and fixed_cost else 0
        candidates.add(ceil_to_pack(max(q, moq), pack_size, moq))

    for price in [base_price, *(decimal_value(x["unit_price"]) for x in breaks)]:
        add_eoq(price, fee + shipping)
        # Re-evaluate the discount threshold using the lower all-unit holding cost.
        if price != base_price:
            add_eoq(price, fee)
    prices = [base_price, *(decimal_value(x["unit_price"]) for x in breaks)]
    for price in prices:
        for threshold in (int(x["min_quantity"]) for x in breaks):
            candidates.add(ceil_to_pack(threshold, pack_size, moq))
        if price > ZERO and free_threshold > ZERO:
            candidates.add(ceil_to_pack(int((free_threshold / price).to_integral_value(
                rounding=ROUND_CEILING
            )), pack_size, moq))
        if price > ZERO and min_amount > ZERO:
            candidates.add(ceil_to_pack(int((min_amount / price).to_integral_value(
                rounding=ROUND_CEILING
            )), pack_size, moq))

    evaluated: list[dict[str, object]] = []
    for quantity in sorted(q for q in candidates if q > 0):
        try:
            cost = delivered_order_cost(offer, [(quantity, base_price, breaks)])
        except ValueError as exc:
            if "minimum" in str(exc):
                continue
            raise
        unit_price = unit_price_for_quantity(base_price, breaks, quantity)
        fixed = cost["order_fee"] + cost["shipping_fee"]
        annual_holding = unit_price * holding_rate
        if annual_demand == ZERO:
            annual_total = ZERO
        else:
            annual_total = (
                annual_demand * unit_price
                + annual_demand / Decimal(quantity) * fixed
                + Decimal(quantity) / Decimal(2) * annual_holding
            )
        evaluated.append({
            "quantity": quantity,
            "unit_price": unit_price,
            "delivered_order_total": cost["total"],
            "annual_relevant_cost": annual_total,
        })
    return evaluated


def best_eoq_candidate(
    annual_demand: Decimal,
    offer: Mapping[str, object],
    holding_rate: Decimal = DEFAULT_HOLDING_RATE,
) -> dict[str, object]:
    candidates = eoq_candidates(annual_demand, offer, holding_rate)
    return min(candidates, key=lambda item: (item["annual_relevant_cost"], item["quantity"]))
