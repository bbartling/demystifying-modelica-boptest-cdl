"""Zones side by side: what a sensor showed, what EnergyPlus gave, what was predicted, and the difference.

One form for a replay of a recording, for live predictions and for a plain run without a building. Predictions are taken as they were stored
and never computed again, so a reading that came later changes only what they are compared with. Every value that is no ordinary reading has
its own state and is left out of the scores. The difference is measured minus predicted, in kelvin.
"""
from __future__ import annotations

import datetime as dt
import math
import os
from bisect import bisect_right
from typing import Any, Iterable, Mapping, Sequence

from . import telemetry
from .detect import states_of
from .forecast import STEP, iso
from .telemetry import HOUSE, Known, LIMITS_C, minute_of, truth  # noqa: F401  the rule for the reading that counts is there

FORMAT = "twin-zone-comparison/v1"
STALE_MOST = 30  # minutes. TWIN_OLD_READING_MINUTES may shorten it


def stale() -> dt.timedelta:
    """How old the last good reading of a zone may be to be shown still, with its age. Never for a score, a prediction or a command."""
    raw = (os.environ.get("TWIN_OLD_READING_MINUTES") or "").strip()
    if raw and not (raw.isdigit() and int(raw) <= STALE_MOST):
        raise ValueError(f"TWIN_OLD_READING_MINUTES is a whole number of minutes from 0 to {STALE_MOST}")
    return dt.timedelta(minutes=int(raw or STALE_MOST))


LATE = dt.timedelta(seconds=60)
MADE_UP = {"imputed", "estimated", "interpolated", "substituted", "held"}
SIGN = "measured minus predicted; above zero the room is warmer than predicted"
STATES = {
    "ok": "a good reading of this minute", "stale": "no reading in this minute; the last good one is shown with its age", "imputed": "the source filled this value in; nobody measured it", "missing": "no reading, and no good one shortly before",
    "bad": "the source says that this reading is not usable", "out_of_range": "outside the range of the sensor", "unmapped": "no sensor is assigned to this zone", "unavailable": "a sensor is assigned, but this model can not be compared with it",
}
MODES = {"simulation": "EnergyPlus alone. No building is connected and nothing is measured", "replay": "A recording, played again. Each prediction used only what had arrived by then", "live": "Predictions one minute ahead, compared as readings come in"}
# Why a minute is not in a score, in the order in which it is asked. The empty text means that it is.
NOT_SCORED = {
    "withheld": "no prediction was issued", "warming": "EnergyPlus was still warming up", "no_prediction": "the model gave no value", "provisional": "the minute is so new that its reading may still come or change", "no_measurement": "no usable reading of this minute",
    "withdrawn": "the reading was withdrawn or corrected to an unusable one", "measured_before_stored": "the reading was made before the prediction was on disk", "no_simulation": "no value of EnergyPlus alone", "no_earlier_measurement": "no earlier reading, so it can not be compared with 'nothing changes'",
}
POLICY = {
    "alignment": "A reading belongs to the minute in which it was made. It is compared with the prediction for the end of that minute; of several usable ones the newest counts",
    "revision": "The highest revision counts, also when it withdraws a reading. A prediction is never changed",
    "fair": "Prediction, EnergyPlus alone and 'nothing changes' are scored over the same minutes",
}
WARNING = "A difference alone does not say what is wrong. It can come from the model, the weather, the sensor, the controls or the equipment."


def zones_of(built: Mapping[str, Any], bindings: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Every zone of the model with the sensor that stands for its air temperature, or why there is none."""
    rows = [b for b in bindings if b["kind"] == "observation" and (b.get("twin") == HOUSE or str(b.get("twin") or "").endswith(".temp_c"))]
    out, only = [], len(built["zones"]) == 1
    for z in built["zones"]:
        own = [b for b in rows if b.get("object") == z["id"] or only and b["twin"] == HOUSE]
        good = next((b for b in own if b["status"] == "ok"), None)
        best = good or next(iter(own), None)
        out.append({"id": z["id"], "name": z["name"], "point": best["point"] if best else None, "twin": best["twin"] if best else None, "unit": best["unit"] if best else None, "sensor": "ok" if good else "unavailable" if best else "unmapped",
                    "why": None if good else best["why"] if best else STATES["unmapped"]})
    return out


def reading(known: Known, name: str, target: dt.datetime) -> dict[str, Any]:
    """What stands for the minute that ends at target. Only an ordinary reading of that minute has the state ok."""
    order = known.order.get(name, ())
    at = bisect_right(order, target)
    low, high = known.header.points[name].get("range") or (None, None)
    found, worst = None, None
    while at and order[at - 1] > target - STEP:
        row = known.at(name, order[at - 1])
        if row["good"]:
            found = row
            break
        worst = worst or row
        at -= 1
    if found:
        state = "ok" if low is not None or LIMITS_C[0] <= found["value"] <= LIMITS_C[1] else "out_of_range"
        versions = known.rows[name][found["event"]]
        return {"state": state, "value": round(found["value"], 4), "age_s": 0, "late": found["receipt"] > target + LATE, "corrected": len(versions) > 1}
    if worst:
        value = _converted(known, name, worst)
        state = "imputed" if worst["quality"] in MADE_UP else "out_of_range" if worst["why"] == telemetry.OUTSIDE else "bad"
        return {"state": state if value is not None else "bad", "value": value, "age_s": 0, "late": False, "corrected": False}
    return older(known, name, target)


def older(known: Known, name: str, target: dt.datetime) -> dict[str, Any]:
    """The last good reading before this minute with its age, only to be shown. It is never scored."""
    order = known.order.get(name, ())
    at = bisect_right(order, target - STEP)
    while at and order[at - 1] >= target - stale():
        row = known.at(name, order[at - 1])
        if row["good"]:
            return {"state": "stale", "value": round(row["value"], 4), "age_s": round((target - row["event"]).total_seconds()), "late": False, "corrected": False}
        at -= 1
    return {"state": "missing", "value": None, "age_s": None, "late": False, "corrected": False}


def _converted(known: Known, name: str, row: Mapping[str, Any]) -> float | None:
    if not telemetry._finite(row["value"]):
        return None
    if row["why"] == telemetry.OUTSIDE:  # converted before it was refused
        return round(row["value"], 4)
    try:
        return round(telemetry.convert(float(row["value"]), row["unit"], known.units.get(name, row["unit"])), 4)
    except ValueError:
        return None


def _errors(rows: Sequence[float]) -> dict[str, Any] | None:
    return {"bias": round(math.fsum(rows) / len(rows), 4), "rmse": round(math.sqrt(math.fsum(x * x for x in rows) / len(rows)), 4)} if rows else None


def why_not(*, withheld: bool, warm: bool, value: Any, provisional: bool, measured: Any, withdrawn: bool, stored_first: bool, simulated: Any, last: Any) -> str:
    """The one rule for every score: '' when the minute counts, else a key of NOT_SCORED."""
    return ("withheld" if withheld else "warming" if not warm else "no_prediction" if value is None else "provisional" if provisional else "withdrawn" if withdrawn else "no_measurement" if measured is None
            else "measured_before_stored" if not stored_first else "no_simulation" if simulated is None else "no_earlier_measurement" if last is None else "")


def tally(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """rows: not_scored, measured, predicted, simulated and last. Every minute is either scored or counted under its reason."""
    fair, lost = [r for r in rows if not r["not_scored"]], {}
    for r in rows:
        if r["not_scored"]:
            lost[r["not_scored"]] = lost.get(r["not_scored"], 0) + 1
    against = lambda key: _errors([r["measured"] - r[key] for r in fair])
    return {"minutes": len(rows), "scored": len(fair), "coverage": round(len(fair) / len(rows), 4) if rows else None, "not_scored": {k: lost[k] for k in NOT_SCORED if k in lost},
            "corrected": against("predicted"), "simulated": against("simulated"), "nothing_changes": against("last")}


def local(target: dt.datetime, tz: str | None) -> str:
    """With its UTC offset, so that the hour that comes twice in autumn has two names."""
    return target.astimezone(telemetry.clock.zone(tz) if tz else dt.timezone.utc).isoformat(timespec="minutes")


def build(mode: str, built: Mapping[str, Any], bindings: Sequence[Mapping[str, Any]], records: Sequence[Mapping[str, Any]], known: Known | None, *, origin: str | None, tz: str | None, first: int = 0, limit: int = 240, zone: str | None = None, more: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """records: stored steps. first and limit choose the minutes that are sent; the scores are always over all of them.

    A record of the live service carries its verdict per point in "judged", with the reading that counts. A live record without one is not scored.
    A replay has none: there every reading of the recording is known, and nothing is warming or provisional after its lead-in.
    """
    records = [r for r in records if r["status"] != "lead-in"]
    zones, targets = zones_of(built, bindings), [dt.datetime.fromisoformat(r["target"]) for r in records]
    if zone is not None and zone not in {z["id"] for z in zones}:
        raise KeyError(f"no zone {zone}")
    window = slice(max(0, first), max(0, first) + limit)
    twins = {b["point"]: b["twin"] for b in bindings if b["status"] == "ok" and b["kind"] in ("observation", "feedback")}
    working = states_of(records, twins) if known is not None else {}
    for z in zones:
        name, cells = z["point"], []
        for i, (r, target) in enumerate(zip(records, targets)):
            p = r["predictions"].get(name) if name else r["zones"].get(z["id"]) if "zones" in r else None
            p = p or {}
            seen = reading(known, name, target) if known is not None and z["sensor"] == "ok" else {"state": z["sensor"], "value": None, "age_s": None, "late": False, "corrected": False}
            issued = r["status"] == "issued" and p.get("value") is not None
            verdict = (r.get("judged") or {}).get(name) or {"measured": None, "not_scored": "no_prediction"} if mode == "live" else None
            if verdict is not None and verdict["measured"] is not None:
                seen = {**seen, "value": verdict["measured"], "state": "ok", "age_s": 0}
            elif verdict is not None and seen["state"] == "ok":  # it came after the last decision and is judged with the next
                seen = older(known, name, target)
            good = seen["value"] if seen["state"] == "ok" else None
            lost = verdict["not_scored"] if verdict is not None else why_not(withheld=r["status"] == "withheld", warm=True, value=p.get("value"), provisional=False, measured=good, withdrawn=False, stored_first=True, simulated=p.get("simulated"), last=p.get("last"))
            cells.append({"measured": seen["value"], "state": seen["state"], "age_s": seen["age_s"], "late": seen["late"], "corrected_later": seen["corrected"], "simulated": p.get("simulated"), "corrected": p.get("value") if issued else None,
                          "last": p.get("last"), "prediction": "issued" if issued else "withheld" if r["status"] == "withheld" else "none", "mode": working[name][i] if name in working else "?",
                          "residual": round(seen["value"] - p["value"], 4) if issued and seen["state"] == "ok" else None, "predicted": p.get("value"), "not_scored": lost})
        shown = cells[window]
        z |= {k: [c[k] for c in shown] for k in ("measured", "simulated", "corrected", "residual", "state", "prediction", "age_s", "mode", "not_scored")}
        z |= {"late": [r["k"] for r, c in zip(records[window], shown) if c["late"]], "corrected_later": [r["k"] for r, c in zip(records[window], shown) if c["corrected_later"]]}
        z["states"] = {s: n for s in STATES if (n := sum(c["state"] == s for c in cells))}
        z["score"] = {"all": tally(cells), "modes": {m: tally([c for c in cells if c["mode"] == m]) for m in sorted({c["mode"] for c in cells})}} if known is not None and z["sensor"] == "ok" else None
    out = {"format": FORMAT, "mode": mode, "mode_text": MODES[mode], "origin": origin, "tz": tz, "units": {"temperature": "degC", "difference": "K"}, "sign": SIGN, "warning": WARNING, "states": STATES, "policy": {**POLICY, "not_scored": NOT_SCORED, "old_reading_shown_minutes": int(stale() / STEP)}, **(more or {}),
           "minutes": [{"k": r["k"], "issue_at": r["issue_at"], "target": r["target"], "local": local(t, tz), "status": r["status"]} for r, t in zip(records[window], targets[window])], "first": window.start, "total": len(records), "zones": zones}
    if zone is not None:
        out["equipment"] = _equipment(zone, bindings, records[window], targets[window], known)
    return out


def _equipment(zone: str, bindings: Sequence[Mapping[str, Any]], records: Sequence[Mapping[str, Any]], targets: Sequence[dt.datetime], known: Known | None) -> dict[str, Any]:
    """What was asked for, apart from what the equipment then did. A command is no proof that anything moved."""
    mine = [b for b in bindings if zone in b["zones"] and b["status"] == "ok"]
    commands = [{"point": b["point"], "twin": b["twin"], "unit": b["twin_unit"], "requested": [(r["commands"].get(b["twin"]) or {}).get("requested") for r in records], "used_by_model": [(r["commands"].get(b["twin"]) or {}).get("used") for r in records],
                 "held_in_model": [r["applied"].get(b["twin"]) for r in records]} for b in mine if b["kind"] == "command"]
    responses = [{"point": b["point"], "twin": b["twin"], "unit": b["twin_unit"], "kind": b["kind"], "measured": [_own(known, b["point"], t) for t in targets], "simulated": [(r["predictions"].get(b["point"]) or {}).get("simulated") for r in records]}
                 for b in mine if b["kind"] in ("feedback", "observation") and not b["twin"].endswith(".temp_c") and b["twin"] != HOUSE]
    return {"zone": zone, "commands": commands, "responses": responses, "note": "Commands are what a controller asked for. Responses are readings of the equipment. Nothing here was sent to a building."}


def _own(known: Known | None, name: str, target: dt.datetime) -> float | None:
    row = known.newest(name, target, target - STEP) if known is not None else None
    return round(row["value"], 4) if row else None


def of_run(built: Mapping[str, Any], points: Sequence[Mapping[str, Any]], samples: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The samples of a plain run in the form of stored steps. It has no prediction and no reading."""
    ids = [z["id"] for z in built["zones"]]
    name_of = {p["object"]: p["name"] for p in points if p.get("object") in ids and p["name"].endswith(".temp_c")} or ({ids[0]: HOUSE} if len(ids) == 1 else {})
    return [{"k": s["step_index"], "issue_at": None, "target": s["ts"], "status": "simulated", "predictions": {}, "commands": {}, "applied": {}, "zones": {z: {"simulated": s["values"].get(n)} for z, n in name_of.items()}} for s in samples]
