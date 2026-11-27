"""Pure, deterministic inventory planning calculations."""
from dataclasses import dataclass
from math import ceil


@dataclass(frozen=True)
class ReorderPlan:
    quantity: int
    inventory_position: int
    target_stock: int


def inventory_position(on_hand: int, on_order: int, reserved: int = 0) -> int:
    if min(on_hand, on_order, reserved) < 0:
        raise ValueError("inventory counts cannot be negative")
    return on_hand + on_order - reserved


def reorder_quantity(on_hand: int, on_order: int, reserved: int,
                     daily_demand: float, lead_time_days: int,
                     safety_days: int, pack_size: int = 1) -> ReorderPlan:
    if daily_demand < 0 or lead_time_days < 0 or safety_days < 0 or pack_size < 1:
        raise ValueError("demand and days must be nonnegative; pack_size must be positive")
    position = inventory_position(on_hand, on_order, reserved)
    target = ceil(daily_demand * (lead_time_days + safety_days))
    shortage = max(0, target - position)
    qty = ceil(shortage / pack_size) * pack_size
    return ReorderPlan(qty, position, target)


def risk_level(days_cover: float, lead_time_days: int) -> str:
    if days_cover < 0 or lead_time_days < 0:
        raise ValueError("days cannot be negative")
    if days_cover <= lead_time_days:
        return "critical"
    if days_cover <= lead_time_days * 1.5:
        return "watch"
    return "healthy"


def within_budget(lines: list[tuple[int, float]], budget: float) -> bool:
    if budget < 0 or any(qty < 0 or price < 0 for qty, price in lines):
        raise ValueError("budget, quantities, and prices must be nonnegative")
    return sum(qty * price for qty, price in lines) <= budget
