"""A fresh simulated year of one model, now, with everything that decides its result written beside it.

This is not a score. A score compares a year with measured bills, and the stored one of GET /api/calibration/guideline14 is a file that was
written once. This module runs EnergyPlus again and never takes an earlier answer from the cache.

Two controllers can be used. `native` is what the model file says: its own schedules and thermostats decide, and nothing outside EnergyPlus is
needed. `cdl_thermostat` lets the CDL thermostat decide once a minute from the same setpoint schedules, as the edge device does. It is an FMU,
compiled from the same HeatingThermostat.mo that is translated to JavaScript for the edge (see controller/CDL.md). EnergyPlus gives the
temperatures, the FMU decides, and its answer goes back through the setpoint actuators.
"""
from __future__ import annotations

import hashlib
import threading
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from . import idf, model, physics, profiles, study, weather_label

THERMOSTAT = Path(__file__).resolve().parents[1] / "controller" / "controller_service.py"
FMU = THERMOSTAT.with_name("heating_thermostat.fmu")
NATIVE, CDL = "native", "cdl_thermostat"
CONTROLLERS = {
    NATIVE: {"id": NATIVE, "label": "Schedules and thermostats of the model file", "runs_in": "EnergyPlus", "fmu": False},
    CDL: {"id": CDL, "label": "CDL thermostat, once a minute", "runs_in": "FMU beside EnergyPlus, through its setpoint actuators", "fmu": True},
}
LONGEST_S = 12 * 3600  # a year of a very large building takes hours
NOTE = "A simulated year is not a measurement. Two controllers that use the same energy are not both right; they only do the same in this model."


def thermostats(m: idf.Model) -> list[dict[str, str]]:
    """Every controlled zone with its two setpoint schedules. ValueError when the CDL thermostat can not take the place of one."""
    lists = {i.get(0).casefold(): [f for f in i.fields[1:] if f] for i in m.all("ZoneList")}
    dual = {i.get(0).casefold(): i for i in m.all("ThermostatSetpoint:DualSetpoint")}
    out = []
    for item in m.all("ZoneControl:Thermostat"):
        kinds = [(item.get(n), item.get(n + 1)) for n in range(3, len(item.fields) - 1, 2) if item.get(n)]
        if len(kinds) != 1 or kinds[0][0].casefold() != "thermostatsetpoint:dualsetpoint" or kinds[0][1].casefold() not in dual:
            raise ValueError(f"the CDL thermostat needs one dual setpoint, and {item.get(0)} has {', '.join(k for k, _ in kinds) or 'none'}. Use the native controller")
        points = dual[kinds[0][1].casefold()]
        for zone in lists.get(item.get(1).casefold(), [item.get(1)]):
            out.append({"zone": zone, "heating_schedule": points.get(1), "cooling_schedule": points.get(2)})
    if not out:
        raise ValueError("no zone of this model has a thermostat")
    if {i.kind.casefold() for i in m.items} & {"zonecontrol:thermostat:stageddualsetpoint", "zonecontrol:thermostat:operativetemperature"}:
        raise ValueError("the model controls by operative temperature or in stages, which the CDL thermostat does not do. Use the native controller")
    return out


def control(m: idf.Model) -> dict[str, Any]:
    """What study.simulate needs to let the CDL thermostat decide."""
    enable = profiles.io_map()["inputs"]["unit_enable"]
    house = not profiles.house_missing(m)
    return {"file": str(THERMOSTAT), "fmu": str(FMU), "step_s": 60, "zones": thermostats(m), "enable": [enable["type"], enable["control"], enable["key"]] if house else None}


def plan(text: str, controllers: Sequence[str], steps: int | None, sch: Any = None) -> list[dict[str, Any]]:
    m = idf.Model(text, sch)
    own = physics.Reading(m).steps()
    out = []
    for name in dict.fromkeys(controllers):
        rate = 60 if name == CDL else steps or own  # the thermostat decides once a minute
        if name == CDL and steps not in (None, 60):
            raise ValueError("the CDL thermostat decides once a minute, so its year has 60 steps an hour")
        out.append({"controller": name, "steps_per_hour": rate, "text": study.period_text(text, steps=rate), "control": control(m) if name == CDL else None})
    return out


def weather(data: bytes) -> dict[str, Any]:
    head = data.split(b"\n", 1)[0].decode("latin-1").strip()
    return {"sha256": hashlib.sha256(data).hexdigest(), "station": weather_label.from_epw_header(head) if head.startswith("LOCATION,") else None}


def methods(m: idf.Model) -> dict[str, Any]:
    """The physics settings that matter most, and the profiles that this model already follows in every setting."""
    r = physics.Reading(m)
    return {**{k: r.value(k) for k in ("conduction", "inside_convection", "outside_convection", "zone_air")},
            "profiles": [p["id"] for p in map(lambda p: physics.profile_state(p, r), physics.catalog()["profiles"]) if p["usable"] and not p["changes"]]}


def _schedules(m: idf.Model) -> dict[str, Any]:
    kinds = [i for i in m.items if i.kind.casefold().startswith("schedule:") and i.get(0)]
    try:
        zones: Any = thermostats(m)
    except ValueError:
        zones = None  # shown as it is: this model has another kind of thermostat
    return {"count": len(kinds), "setpoints": zones}


def _against_reference(monthly: Sequence[float], same_inputs: bool, controller: str, steps: int, own: int) -> dict[str, Any] | None:
    """The stored year beside this one, and the stored bills. Only for the house that has them."""
    if not same_inputs:
        return None
    base = model.calibration()
    bills = [r["bill_kwh"] for r in base["months"]]
    stored = [r["model_kwh"] for r in base["months"]]
    gap = max(abs(a - b) for a, b in zip(monthly, stored))
    return {"bills": base["target"]["kind"], "score": study.score(bills, list(monthly)), "largest_month_difference_kwh": round(gap, 2),
            "repeats_stored_score": gap <= 0.02 if controller == NATIVE and steps == own else None}


def run(cases: Sequence[Mapping[str, Any]], snap: Any, weather: bytes, adapter: Any, decision: Mapping[str, Any], labels: Mapping[str, Any], stop: threading.Event,
        progress: Callable[[int, int], None]) -> dict[str, Any]:
    m = idf.Model(snap.text, idf.schema(adapter.root))
    own, rows = physics.Reading(m).steps(), []
    for n, c in enumerate(cases):
        r = study.simulate(c["text"], weather, adapter.root, LONGEST_S, stop, c["control"], days=lambda d, n=n: progress(min(365 * n + d, 365 * (n + 1) - 1), 365 * len(cases)))
        if r["steps"] != 365 * 24 * r["steps_per_hour"]:
            raise RuntimeError(f"EnergyPlus reported {r['steps']} steps and a year has {365 * 24 * r['steps_per_hour']}")
        year = {k: round(sum(v), 2) for k, v in r["monthly_kwh"].items()}
        rows.append({"controller": CONTROLLERS[c["controller"]], "steps_per_hour": r["steps_per_hour"], "monthly_kwh": {k: [round(x, 2) for x in v] for k, v in r["monthly_kwh"].items()}, "annual_kwh": year,
                     "peak_w": {k: p["w"] for k, p in r["peak_w"].items()}, "hvac_starts": r["hvac_starts"], "decisions": r["decisions"], "runtime_s": r["runtime_s"],
                     "log": {k: v for k, v in (r["log"] or {}).items() if k != "messages"}, "messages": (r["log"] or {}).get("messages", [])[:10],
                     "reference": _against_reference(r["monthly_kwh"].get("electricity", []), decision["applies"] is True, c["controller"], r["steps_per_hour"], own), "result": r})
        progress(365 * (n + 1), 365 * len(cases))
    gap = None
    if len(rows) == 2:
        d = study.differences(rows[0]["result"], rows[1]["result"])
        gap = {"from": rows[0]["controller"]["id"], "to": rows[1]["controller"]["id"], "energy": d["energy"], "zone_temperature_k": d["zone_temperature_k"]}
    for row in rows:
        del row["result"]
    return {"days": 365, "runs": rows, "difference": gap, "model": snap.identity(), "engine": adapter.build(), "model_steps_per_hour": own, "schedules": _schedules(m), "score_of_model": decision["status"], **labels, "note": NOTE}
