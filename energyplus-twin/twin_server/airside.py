"""Heat balances and operating states of an air system, from one sample of a run.

Everything is on the basis that EnergyPlus uses: mass flows are kg of dry air per second, and enthalpies are J per kg of dry air of moist air.
Sensible heat is taken at the lower of the two humidity ratios, so the rest is latent. Mixing a dry-air heat capacity with a moist enthalpy
would give a false difference of about 2 %.

A balance is only judged when enough air flows. With almost no flow a node keeps an old temperature and the quotient means nothing.
"""
from __future__ import annotations

from typing import Any, Mapping

FORMAT = "twin-airside/v1"
LOW_FLOW = 0.02  # kg/s; below this no balance is judged
CLOSE_W, CLOSE_SHARE = 15.0, 0.03  # a balance closes within the larger of the two
RUNNING_W = 50.0
HOT_AIR_C = 45.0  # above this supplied air stays at the ceiling in most rooms, and electric coils usually have a limit


def enthalpy(t: float, w: float) -> float:
    return 1004.84 * t + w * (2.50094e6 + 1858.95 * t)


def heat(flow: float, t1: float, w1: float, t2: float, w2: float) -> dict[str, float]:
    """Heat given to the air between two nodes in W. Cooling is negative."""
    dry = min(w1, w2)
    total, sensible = flow * (enthalpy(t2, w2) - enthalpy(t1, w1)), flow * (enthalpy(t2, dry) - enthalpy(t1, dry))
    return {"total_w": round(total, 2), "sensible_w": round(sensible, 2), "latent_w": round(total - sensible, 2)}


def _row(item: Mapping[str, Any], what: str, flow: Any, a: tuple[Any, Any], b: tuple[Any, Any], reported: Mapping[str, Any], nodes: tuple[Any, Any], note: str = "") -> dict[str, Any]:
    row = {"id": item["id"], "name": item["name"], "category": item["category"], "what": what, "entering_node": nodes[0], "leaving_node": nodes[1], "flow_kg_s": flow, "entering_c": a[0], "entering_w": a[1], "leaving_c": b[0], "leaving_w": b[1],
           "air": None, "reported": dict(reported), "difference_w": None, "state": "", "why": note}
    if None in (flow, *a, *b) or None in reported.values():
        lost = [n for n, v in (("flow", flow), ("entering temperature", a[0]), ("entering humidity", a[1]), ("leaving temperature", b[0]), ("leaving humidity", b[1]), *reported.items()) if v is None]
        return {**row, "state": "unknown", "why": f"no value for {', '.join(lost)}"}
    if flow < LOW_FLOW:
        return {**row, "state": "not judged", "why": f"{flow:.3g} kg/s is less than {LOW_FLOW:g} kg/s"}
    row["air"] = heat(flow, *a, *b)
    row["difference_w"] = {k: round(row["air"][k] - v, 2) for k, v in reported.items()}
    size = max(abs(v) for v in reported.values())
    closed = all(abs(d) <= max(CLOSE_W, CLOSE_SHARE * size) for d in row["difference_w"].values())
    return {**row, "state": "closes" if closed else "does not close"}


def describe(graph: Mapping[str, Any], sample: Mapping[str, Any]) -> dict[str, Any]:
    items = {e["id"]: e for e in graph["equipment"]}
    known = {(p["object"], p["name"].rpartition(".")[2]): p["name"] for p in graph["points"] if p["direction"] == "output"}  # a name may carry its kind when two objects share it
    get = lambda i, leaf: sample.get(known.get((i, leaf)))
    rows, states = [], []
    loops = [e for e in items.values() if e["category"] == "air loop"]

    def loop_of(e: Mapping[str, Any]) -> str | None:
        while e and e["category"] != "air loop":
            e = items.get(e.get("parent"))
        return e["id"] if e else None

    by_node: dict[str, list[tuple[Any, Any]]] = {}
    for e in items.values():
        for side, names in (("inlet", e.get("inlets") or ()), ("outlet", e.get("outlets") or ())):
            if len(names) == 1:
                by_node.setdefault(names[0], []).append((get(e["id"], f"{side}_temp_c"), get(e["id"], f"{side}_humidity_ratio")))
    for l in loops:
        for n in (l.get("outlets") or ())[:1]:
            by_node.setdefault(n, []).append((get(l["id"], "supply_temp_c"), get(l["id"], "supply_humidity_ratio")))

    def at(node: str | None) -> tuple[Any, Any]:
        seen = by_node.get(node, ())
        return next((t for t, _ in seen if t is not None), None), next((w for _, w in seen if w is not None), None)

    active_cooling: dict[str, float] = {}
    for e in items.values():
        i, kind = e["id"], e["category"]
        nodes = ((e.get("inlets") or [None])[0], (e.get("outlets") or [None])[-1])
        if kind == "cooling coil":
            total, sensible = get(i, "total_cooling_w"), get(i, "sensible_cooling_w")
            rows.append(_row(e, "cooling", get(i, "inlet_flow_kg_s"), at(nodes[0]), at(nodes[1]), {"total_w": None if total is None else -total, "sensible_w": None if sensible is None else -sensible}, nodes))
            if total and total > RUNNING_W and loop_of(e):
                active_cooling[loop_of(e)] = active_cooling.get(loop_of(e), 0) + total
        elif kind == "fan" and loop_of(e):
            # The fan sits after the heating coil here; its motor heats the air, so the coil does not see the supply temperature.
            power, before = get(i, "power_w"), items.get(next((c["from"] for c in graph["connections"] if c["to"] == i), None))
            warm = get(before["id"], "heating_w") if before and before["category"] == "heating coil" else None
            start = at((before.get("inlets") or [None])[0]) if warm is not None else at(nodes[0])
            row = _row(e, "fan heat" + (f" with {before['name']}" if warm is not None else ""), get(i, "flow_kg_s"), start, at(nodes[1]), {"total_w": None if power is None else power + (warm or 0)}, ((before.get("inlets") or [None])[0] if warm is not None else nodes[0], nodes[1]))
            if row["state"] == "does not close":
                row["why"] = "a motor outside the air stream gives less heat to the air than it uses"
            rows.append(row)
    loop_w = {l["id"]: get(l["id"], "supply_humidity_ratio") for l in loops}
    for e in items.values():
        if e["category"] != "air terminal":
            continue
        i, loop = e["id"], loop_of(e) or next((l["id"] for l in loops if set(e.get("serves", ())) & set(l.get("serves", ()))), None)
        coil = next((c for c in items.values() if c.get("parent") == i and c["category"] == "heating coil"), None)
        flow, w, tin, tout = get(i, "outlet_flow_kg_s"), loop_w.get(loop), get(i, "inlet_temp_c"), get(i, "outlet_temp_c")
        reheat = get(coil["id"], "heating_w") if coil else None
        nodes = ((e.get("inlets") or [None])[0], (e.get("outlets") or [None])[-1])
        if coil:
            rows.append(_row(e, "reheat", flow, (tin, w), (tout, w), {"total_w": reheat}, nodes))
        zone = (e.get("serves") or [None])[0]
        temp, low, high = (get(zone, leaf) for leaf in ("temp_c", "heating_setpoint_sensed_c", "cooling_setpoint_sensed_c"))
        damper, least = get(i, "damper_fraction"), get(i, "min_flow_sensed_fraction")
        found = []
        if flow is not None and flow < 1e-4:
            found.append(("no air", "The terminal gets no air. Its temperatures are old values."))
        elif damper is not None:
            at_least = least is not None and damper <= least + 0.01
            if at_least:
                found.append(("minimum flow", f"The damper is at its minimum of {least:.0%}."))
            if damper >= 0.99:
                found.append(("fully open", "The damper is fully open." + (f" The zone is {temp - high:.1f} K above its cooling setpoint." if None not in (temp, high) and temp > high + 0.2 else "")))
            if at_least and None not in (temp, high) and temp < high - 0.5 and reheat and reheat > RUNNING_W and loop in active_cooling:
                found.append(("reheat of cooled air", f"The air is cooled at the unit and heated again here with {reheat:.0f} W, because the minimum flow carries more cooling than the zone needs."))
            elif reheat and reheat > RUNNING_W and loop in active_cooling:
                found.append(("cooling and reheat together", f"The unit cools while this terminal heats with {reheat:.0f} W."))
            if None not in (temp, low) and temp < low - 0.2 and at_least:
                found.append(("too cold", f"The zone is {low - temp:.1f} K below its heating setpoint."))
            if tout is not None and tout > HOT_AIR_C:
                found.append(("very warm supply air", f"{tout:.0f} °C leaves the terminal. The model sets no limit to the reheat air; a real coil would switch off or the flow would rise."))
        states.append({"terminal": i, "name": e["name"], "zone": zone, "air_loop": loop, "damper": damper, "minimum": least, "flow_kg_s": flow, "reheat_w": reheat, "states": [{"id": a, "text": b} for a, b in found]})
    return {"format": FORMAT, "basis": "kg of dry air; enthalpy of moist air per kg of dry air; sensible heat at the lower humidity ratio", "limits": {"low_flow_kg_s": LOW_FLOW, "closes_within_w": CLOSE_W, "or_share": CLOSE_SHARE}, "balances": rows, "terminals": states}
