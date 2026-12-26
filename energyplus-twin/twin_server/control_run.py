"""Input shaping, equipment-call expansion, control_owner and optional API key."""
from __future__ import annotations

from typing import Any, Mapping

MARGIN_K = 2.0
EQUIPMENT_KEYS = frozenset({"heat_call", "cool_call"})
WRITE_KEYS = frozenset({
    "heating_setpoint_c", "cooling_setpoint_c", "unit_enable", "fan_override", "heat_call", "cool_call",
})


def adapter_writable_names(adapter: Any | None) -> frozenset[str]:
    if adapter is None:
        return frozenset()
    try:
        return frozenset(p.name for p in adapter.points() if getattr(p, "writable", False))
    except (AttributeError, TypeError, ValueError):
        return frozenset()


def writable_keys(adapter: Any | None = None) -> frozenset[str]:
    return WRITE_KEYS | adapter_writable_names(adapter)


def split_inputs(_controller_id: str, inputs: Mapping[str, Any], adapter: Any | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    """Writable API / adapter points are actuator overrides; other keys are stored as comfort metadata."""
    keys = writable_keys(adapter)
    comfort: dict[str, Any] = {}
    actuator: dict[str, Any] = {}
    for name, value in inputs.items():
        if name in keys:
            actuator[name] = value
        else:
            comfort[name] = value
    return comfort, actuator


def expand_equipment_calls(actuator: Mapping[str, Any], stored: Mapping[str, Any]) -> dict[str, Any]:
    """Map explicit heat/cool commands into actuator setpoints."""
    out = dict(actuator)
    heat_c = float(stored.get("heating_setpoint_c", 21))
    cool_c = float(stored.get("cooling_setpoint_c", 24))
    if out.pop("heat_call", None) == 1:
        out.setdefault("heating_setpoint_c", heat_c + MARGIN_K)
        out["unit_enable"] = 1
    if out.pop("cool_call", None) == 1:
        out.setdefault("cooling_setpoint_c", cool_c - MARGIN_K)
        out["unit_enable"] = 1
    return out


def merge_comfort(run_inputs: Mapping[str, Any], comfort: Mapping[str, Any]) -> dict[str, Any]:
    merged = dict(run_inputs)
    for name, value in comfort.items():
        if value is None:
            merged.pop(name, None)
        else:
            merged[name] = value
    return merged


def assert_control_owner(run: Mapping[str, Any], client_owner: str | None) -> None:
    want = (run.get("control_owner") or "").strip()
    if not want:
        return
    got = (client_owner or "").strip()
    if got != want:
        from .runner import Busy

        raise Busy(f"another control client owns this run ({want}); send a matching X-Control-Owner header")


def optional_api_key() -> str | None:
    import os

    key = (os.environ.get("TWIN_API_KEY") or "").strip()
    return key or None


def assert_api_auth(authorization: str | None) -> None:
    """When TWIN_API_KEY is set, mutating calls need Authorization: Bearer <key>."""
    want = optional_api_key()
    if not want:
        return
    prefix = "Bearer "
    got = authorization or ""
    if got != prefix + want:
        from .runner import Busy

        raise Busy("API authentication failed; set Authorization Bearer to TWIN_API_KEY")