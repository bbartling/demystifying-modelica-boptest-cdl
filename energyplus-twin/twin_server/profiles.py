"""Which points a run has, what may be written to them, and how a request becomes actuator values.

The house keeps the short names of model/io_map.json, which every older client uses. Any other model gets its points from graph.py.
Both are the same kind of table, so the worker and the API do not know which model they serve.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Mapping

from . import control_run, graph, idf, model, selection

HOUSE = "little-house"
GRAPH = "building-graph"
MIN_GAP_K = 0.5
CIRCULATE_SP = (5.0, 45.0)  # fan forced on without a heating or cooling request: no coil may start
FORMAT = "twin-points/v1"


@lru_cache(maxsize=1)
def io_map() -> dict[str, Any]:
    return json.loads((model.LAB / "model" / "io_map.json").read_text(encoding="utf-8"))


def house_points() -> list[dict[str, Any]]:
    doc, out = io_map(), []
    for name, p in doc["inputs"].items():
        out.append({"name": name, "direction": "input", "unit": p.get("unit"), "value_type": "integer" if p.get("integer") else "number", "writable": True, "low": p["low"], "high": p["high"],
                    "required": True, **({"actuator": [p["type"], p["control"], p["key"]]} if "key" in p else {})})
    out += [{"name": name, "direction": "output", "unit": p["unit"], "value_type": "number", "writable": False, "variable": p["variable"], "key": p["key"], "required": True}
            for name, p in doc["outputs"].items()]
    out.append({"name": "heating_power_w", "direction": "output", "unit": "W", "value_type": "number", "writable": False, "sum": ["compressor_heating_w", "backup_heating_w"], "required": True})
    return out


def house_missing(m: idf.Model) -> list[str]:
    """Names the house points need and this model does not have."""
    names = {f.casefold() for i in m.items for f in i.fields if f}
    keys = {p["key"] for p in (*io_map()["inputs"].values(), *io_map()["outputs"].values()) if "key" in p}
    return sorted(k for k in keys - {"Environment", "Whole Building"} if k.casefold() not in names)


def for_model(text: str, root: Path, choice: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """The point table of a model, with the surfaces that were chosen. It is stored with every run."""
    return _for_model(text, str(root), json.dumps(dict(choice), sort_keys=True) if choice else "")


@lru_cache(maxsize=8)
def _for_model(text: str, root: str, choice: str) -> dict[str, Any]:
    m = idf.Model(text, idf.schema(Path(root)))
    missing = house_missing(m)
    if not missing:
        return {"format": FORMAT, "profile": HOUSE, "points": house_points(), "notes": []}
    if not choice:
        doc, asked = graph.build(m), None
    else:
        asked = selection.resolve(m, selection.read(json.loads(choice)))
        if not asked["fits"]:
            raise ValueError(asked["why"])
        doc = graph.build(m, asked["faces"])
        doc["notes"] += [asked["why"]] if "why" in asked else []
        doc["notes"] += [f"the choice of points names {key} that this model does not have: {', '.join(names[:5])}" + (f" and {len(names) - 5} more" if len(names) > 5 else "") for key, names in asked["missing"].items()]
    chosen = {"surface_points": {k: asked[k] for k in ("choice", "surfaces", "points", "missing", "id")}} if asked else {}
    return {"format": FORMAT, "profile": GRAPH, "points": doc["points"], **chosen, "notes": [*doc["notes"], "not the house, because these names are missing: " + ", ".join(missing[:6])]}


class Table:
    """The rules of one point table."""

    def __init__(self, doc: Mapping[str, Any]):
        self.doc, self.profile = doc, doc["profile"]
        self.points = {p["name"]: p for p in doc["points"]}
        self.inputs = {n: p for n, p in self.points.items() if p["writable"]}

    def spec(self) -> dict[str, Any]:
        """What the worker needs: plain data, because it runs in another process. Two inputs of one actuator are one entry."""
        actuators: dict[str, list[str]] = {}
        for name, p in self.inputs.items():
            if "actuator" in p and p["actuator"] not in actuators.values():
                actuators[name] = p["actuator"]
        return {"outputs": {n: [p["variable"], p["key"]] for n, p in self.points.items() if "variable" in p}, "sums": {n: p["sum"] for n, p in self.points.items() if "sum" in p},
                "actuators": actuators, "required": [n for n, p in self.points.items() if p.get("required")]}

    def check(self, values: Mapping[str, Any]) -> None:
        """Refuse an unknown point or a value outside its limits, before anything is applied."""
        if values.get("heat_call") == 1 and values.get("cool_call") == 1:
            raise ValueError("heat_call and cool_call cannot both be 1")
        for name, value in values.items():
            if name not in self.inputs:
                raise KeyError(f"point is not writable: {name}")
            if value is None:
                continue
            p = self.inputs[name]
            whole = p["value_type"] == "integer"
            if isinstance(value, str) or not p["low"] <= float(value) <= p["high"] or (whole and float(value) != int(value)):
                raise ValueError(f"{name} must be {'0 or 1' if whole else 'from %g to %g' % (p['low'], p['high'])}")

    def check_together(self, commands: Mapping[str, Any], sample: Mapping[str, Any]) -> None:
        """A heating setpoint stays below its cooling setpoint. The model's own value counts for one that is not commanded."""
        if self.profile == HOUSE:
            merged, stored = self.expand(commands), model.calibration()["model"]
            pairs = [(merged.get("heating_setpoint_c"), merged.get("cooling_setpoint_c"), stored["heating_setpoint_c"], stored["cooling_setpoint_c"], "")]
        else:
            pairs = [(commands.get(n), commands.get(p["below"]), sample.get(p["senses"]), sample.get(self.inputs[p["below"]]["senses"]), f"{n}: ") for n, p in self.inputs.items() if p.get("below") in self.inputs]
        for heat, cool, own_heat, own_cool, where in pairs:
            if heat is None and cool is None:
                continue
            heat, cool = (float(a if a is not None else b) if (a is not None or b is not None) else None for a, b in ((heat, own_heat), (cool, own_cool)))
            if heat is not None and cool is not None and heat > cool - MIN_GAP_K:
                raise ValueError(f"{where}heating setpoint {heat:g} must be at least {MIN_GAP_K:g} K below cooling setpoint {cool:g}")

    def expand(self, raw: Mapping[str, Any]) -> dict[str, Any]:
        return control_run.expand_equipment_calls(raw, model.calibration()["model"]) if self.profile == HOUSE else dict(raw)

    def effective(self, raw: Mapping[str, Any]) -> dict[str, Any]:
        """The value asked for at every input, with the equipment calls written out as setpoints."""
        return {**self.expand(raw), **{k: v for k, v in raw.items() if k in control_run.EQUIPMENT_KEYS}}

    def targets(self, effective: Mapping[str, Any]) -> dict[str, float | None]:
        """Input name -> actuator value. None gives the actuator back to the model."""
        out = {n: None if effective.get(n) is None else float(effective[n]) for n, p in self.inputs.items() if "actuator" in p}
        if self.profile != HOUSE:
            return out
        # The enable and the fan override drive one availability schedule.
        enable, fan = out.get("unit_enable"), out.pop("fan_override", None)
        if fan is not None:
            if fan and enable == 0:
                out["heating_setpoint_c"], out["cooling_setpoint_c"] = CIRCULATE_SP
            out["unit_enable"] = 1.0 if fan else 0.0
        return out
