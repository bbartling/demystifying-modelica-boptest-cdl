"""How comfort setpoints, actuator commands, equipment calls and control_owner interact per controller."""
from __future__ import annotations

from typing import Any, Mapping

CDL_PYTHON = "cdl_python"
CDL_EDGE = "cdl_edge_hook"
BUILTIN = "energyplus_builtin"
MARGIN_K = 2.0
COMFORT_KEYS = frozenset({"heating_setpoint_c", "cooling_setpoint_c"})
CDL_ACTUATOR_KEYS = frozenset({"heating_setpoint_c", "cooling_setpoint_c", "unit_enable"})
EQUIPMENT_KEYS = frozenset({"heat_call", "cool_call"})


def uses_comfort_store(controller_id: str) -> bool:
    """CDL owns actuator setpoints; API setpoints are comfort targets only."""
    return controller_id in {CDL_PYTHON, CDL_EDGE}


def split_inputs(controller_id: str, inputs: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Return comfort fields to persist on the run vs values that touch EnergyPlus overrides/commands."""
    comfort: dict[str, Any] = {}
    actuator: dict[str, Any] = {}
    for name, value in inputs.items():
        if value is None:
            continue
        if name in EQUIPMENT_KEYS:
            if controller_id == BUILTIN:
                actuator[name] = value
            continue
        if uses_comfort_store(controller_id) and name in CDL_ACTUATOR_KEYS:
            comfort[name] = value
        else:
            actuator[name] = value
    return comfort, actuator


def expand_equipment_calls(actuator: Mapping[str, Any], comfort: Mapping[str, Any]) -> dict[str, Any]:
    """Map explicit heat/cool commands into the same actuator shape as CDL commands()."""
    out = {k: v for k, v in actuator.items() if v is not None}
    heat_c = float(comfort.get("heating_setpoint_c", 21))
    cool_c = float(comfort.get("cooling_setpoint_c", 24))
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