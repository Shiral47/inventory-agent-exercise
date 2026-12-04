"""Deterministic helpers shared by the simulated clock and its tests."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from hashlib import md5
from typing import Any, Iterable, Mapping

WEEKDAY_FACTORS = {
    # Python weekday(): Monday=0. Sunday-through-Saturday paper sales are
    # 20, 22, 20, 20, 22, 24, 12 when the base is 20.
    6: Decimal("1.00"), 0: Decimal("1.10"), 1: Decimal("1.00"),
    2: Decimal("1.00"), 3: Decimal("1.10"), 4: Decimal("1.20"),
    5: Decimal("0.60"),
}


def daily_simulated_demand(base_amount: Decimal | int | str | float, day: date) -> int:
    """Return whole-unit demand for one day, rounded like PostgreSQL round()."""
    demand = Decimal(str(base_amount)) * WEEKDAY_FACTORS[day.weekday()]
    return max(0, int(demand.quantize(Decimal("1"), rounding=ROUND_HALF_UP)))


def simulate_sales_days(
    start: date,
    target_date: date,
    on_hand: int,
    base_amount: Decimal | int | str | float,
    arrivals: Iterable[Mapping[str, Any]] = (),
) -> tuple[list[dict[str, Any]], int]:
    """Sell on each date in [start, target_date); arrivals precede that day's sale."""
    if on_hand < 0 or target_date < start:
        raise ValueError("invalid simulated sales range or stock")
    by_date: dict[date, int] = {}
    for row in arrivals:
        due = row.get("due_at")
        if not due:
            continue
        due_date = due.date() if isinstance(due, datetime) else date.fromisoformat(str(due)[:10])
        by_date[due_date] = by_date.get(due_date, 0) + int(row.get("quantity", 0))
    rows: list[dict[str, Any]] = []
    day = start
    stock = on_hand
    while day < target_date:
        stock += by_date.get(day, 0)
        demand = daily_simulated_demand(base_amount, day)
        sold = min(stock, demand)
        unmet = demand - sold
        stock -= sold
        rows.append({"sale_date": day, "demand": demand, "quantity": sold,
                     "unmet_quantity": unmet, "on_hand": stock})
        day += timedelta(days=1)
    return rows, stock


def _digest(seed: int, scenario: str, day: date, supplier_id: int, sku: str) -> str:
    key = f"{seed}|{scenario}|{day.isoformat()}|{supplier_id}|{sku}".encode("utf-8")
    return md5(key).hexdigest()


def supplier_message_for(
    seed: int, scenario: str, day: date, supplier_id: int, supplier_name: str,
    sku: str, master_lead_days: int,
) -> dict[str, Any] | None:
    """Create a reproducible fictitious note, or None for a quiet supplier/day."""
    digest = _digest(seed, scenario, day, supplier_id, sku)
    bucket = int(digest[:8], 16) % 100
    stamp = datetime.combine(day, time(), tzinfo=timezone.utc) + timedelta(
        hours=int(digest[8:10], 16) % 24,
        minutes=int(digest[10:12], 16) % 60,
    )
    base = {
        "scenario_key": scenario,
        "supplier_id": supplier_id,
        "supplier_name": supplier_name,
        "affected_skus": [sku],
        "created_at": stamp.isoformat(),
        "source_label": "simulated supplier note; untrusted evidence",
        "lead_time_days_override": None,
    }
    if bucket < 10:
        extra = 2 + int(digest[12:14], 16) % 4
        base.update({
            "message": f"Delivery update: expected lead time for {sku} is {master_lead_days + extra} days.",
            "lead_time_days_override": master_lead_days + extra,
        })
    elif bucket < 20:
        base["message"] = f"Price notice: please confirm the current listed offer for {sku}. Supplier terms were not changed."
    elif bucket < 30:
        base["message"] = f"Routine availability confirmation for {sku}; current listed terms remain in effect."
    else:
        return None
    return base


def generate_supplier_messages(
    old_date: date, new_date: date, seed: int, scenario: str,
    supplier_offers: Iterable[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Generate notes for processed days old_date .. new_date-1, never new_date."""
    messages: list[dict[str, Any]] = []
    day = old_date
    while day < new_date:
        for offer in supplier_offers:
            message = supplier_message_for(
                seed, scenario, day, int(offer["supplier_id"]),
                str(offer["supplier_name"]), str(offer["sku"]),
                int(offer["lead_time_days"]),
            )
            if message:
                messages.append(message)
        day += timedelta(days=1)
    return messages
