"""Messages of EnergyPlus (eplusout.err) as data."""
from __future__ import annotations

import re
from typing import Any

_LINE = re.compile(r"\s*\*\*\s*(Warning|Severe|Fatal|~~~)\s*\*\*\s?(.*)")
QUIET = ("No reporting elements have been requested",)  # values are read through the API instead


def engine_log(text: str, limit: int = 40) -> dict[str, Any] | None:
    """Counts and the first messages. None without a log."""
    if not text:
        return None
    messages: list[dict[str, str]] = []
    for line in text.splitlines():
        if found := _LINE.match(line):
            kind, words = found.groups()
            if kind == "~~~" and messages:
                messages[-1]["message"] += " " + words.strip(". ")
            elif kind != "~~~":
                messages.append({"severity": kind.casefold(), "message": words.strip()})
    messages = [m for m in messages if not m["message"].startswith(QUIET)]
    count = {k: sum(m["severity"] == k for m in messages) for k in ("warning", "severe", "fatal")}
    messages.sort(key=lambda m: ("fatal", "severe", "warning").index(m["severity"]))
    return {**count, "messages": [{**m, "message": m["message"][:600]} for m in messages[:limit]]}


def used_physics(eio: str) -> dict[str, Any] | None:
    """What EnergyPlus reports about its own choices (eplusout.eio with Output:Surfaces:List,Details). None without a report."""
    out: dict[str, Any] = {"surfaces": {}, "room_air": {}, "zone_air": None, "steps_per_hour": None}
    names = {"CTF": "ConductionTransferFunction", "EMPD": "MoisturePenetrationDepthConductionTransferFunction", "CondFD": "ConductionFiniteDifference", "HAMT": "CombinedHeatAndMoistureFiniteElement"}
    for line in eio.splitlines():
        c = [x.strip() for x in line.split(",")]
        if c[0] == "HeatTransfer Surface" and len(c) > 19:
            short = c[4].split(" - ")[0]
            out["surfaces"][c[1].upper()] = {"method": names.get(short, c[4]), "outside_convection": c[18], "inside_convection": c[19]}
        elif c[0] == "RoomAir Model" and len(c) > 2:
            out["room_air"][c[1].upper()] = c[2]
        elif c[0] == "Zone Air Solution Algorithm" and len(c) > 1:
            out["zone_air"] = c[1]
        elif c[0] == "Timesteps per Hour" and len(c) > 1:
            out["steps_per_hour"] = int(c[1])
    return out if out["surfaces"] else None
