"""Human-only controls for the shared inventory simulation."""

from __future__ import annotations

from typing import Any, Mapping

ALLOWED_SCENARIOS = ("disruption", "anomaly", "consolidation", "budget", "injection")
MAX_CLOCK_ADVANCE_MINUTES = 20_160
DEFAULT_SUPPLIER_MESSAGE_SEED = 20_260_301


def _rpc(client: Any, name: str, params: Mapping[str, Any] | None = None) -> Any:
    response = client.rpc(name, dict(params or {})).execute()
    return getattr(response, "data", response)


def reset_scenario(client: Any, scenario: str) -> Any:
    """Reset the shared fixture for a manager-selected scenario."""
    if scenario not in ALLOWED_SCENARIOS:
        raise ValueError("Choose one of the five declared scenarios")
    return _rpc(client, "inventory_reset_demo", {"p_scenario_key": scenario})


def advance_clock(client: Any, minutes: int, seed: int = DEFAULT_SUPPLIER_MESSAGE_SEED) -> Any:
    """Move the shared simulated clock forward by at most the exercise limit."""
    if isinstance(minutes, bool) or not isinstance(minutes, int):
        raise ValueError("minutes must be an integer")
    if not 0 <= minutes <= MAX_CLOCK_ADVANCE_MINUTES:
        raise ValueError("minutes must be from 0 through 20160")
    if isinstance(seed, bool) or not isinstance(seed, int) or not -(2**31) <= seed < 2**31:
        raise ValueError("seed must be a signed 32-bit integer")
    if minutes == 0:
        return {"status": "unchanged", "minutes": 0}
    return _rpc(client, "inventory_advance_demo_clock", {"p_minutes": minutes, "p_seed": seed})


def simulation_snapshot(client: Any) -> dict[str, Any]:
    """Read current simulation state through the fixed public snapshot RPC."""
    snapshot = _rpc(client, "inventory_snapshot")
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get("context"), dict):
        raise RuntimeError("inventory snapshot is unavailable; initialize the demo fixture")
    return snapshot
