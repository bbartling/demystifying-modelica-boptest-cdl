"""Routes that judge stored forecasts against healthy days, and that walk the equipment of a building. Nothing is written to a building.

The only thing stored is a reference: forecasts that a person names as healthy days, with the limits learned from them.
"""
from __future__ import annotations

import base64
import datetime as dt
import hashlib
import json
import time
import uuid
from functools import lru_cache
from typing import Any, Optional

from fastapi import FastAPI, Query
from pydantic import Field

from . import detect, drilldown, forecast, graph, idf, model_workspace, telemetry
from .body import RequestBody
from .store import utc_now

MOST_WITHHELD = 0.1  # a day with a larger share of withheld minutes is no reference
MOST_REFERENCES = 500
AROUND = 60  # minutes before an event for which the excluded ones are listed
NOTE = "An event is a deviation from what healthy reference days showed. It is no proof of a fault."
FAR = dt.datetime(9999, 1, 1, tzinfo=dt.timezone.utc)
# What an agent that knows only /api/agent needs.
READING = ("All of this only reads, except naming healthy days. List the forecasts, take a reference (a person names finished forecasts of healthy days; do not choose them yourself), "
           "ask a forecast for its events, open the evidence of the alarm minute, walk the equipment from the zones and equipment of the event, and ask for the diagnosis of the whole day. "
           "A value with source missing is unknown: say so and do not take the simulated one for it. " + NOTE)
STEPS = [
    {"step": "forecasts", "call": "GET /api/forecasts", "take": {"forecast_id": "forecast_id"}, "gives": "the stored forecasts with model, state and origin"},
    {"step": "name healthy days", "call": "POST /api/diagnosis/references", "body": {"title": "{title}", "forecast_ids": "{healthy_forecast_ids}", "checked_by_note": "{who_checked_and_how}"}, "take": {"reference_id": "reference_id"},
     "gives": "limits learned from at least two finished forecasts that a person found healthy. Never one that is to be judged"},
    {"step": "references", "call": "GET /api/diagnosis/references", "take": {"reference_id": "reference_id"}, "gives": "the references that exist, with model, weather and targets"},
    {"step": "events", "call": "GET /api/forecasts/{forecast_id}/events", "query": {"reference": "{reference_id}"}, "take": {"k": "alarm_minute", "equipment_id": "links.equipment"},
     "gives": "deviations in the order of their alarm, each with the readings it was drawn from; follow next_cursor"},
    {"step": "evidence", "call": "GET /api/forecasts/{forecast_id}/steps/{k}", "gives": "every input of the alarm minute with its event and arrival time, and the chain hash"},
    {"step": "equipment", "call": "GET /api/forecasts/{forecast_id}/equipment/{equipment_id}", "query": {"k": "{k}"}, "take": {"equipment_id": "upstream.id"},
     "gives": "neighbours, values with their source, commands, and what is missing. A zone id also works; a run has the same at /api/runs/{run_id}/equipment/{equipment_id}"},
    {"step": "diagnosis", "call": "GET /api/forecasts/{forecast_id}/diagnosis", "query": {"reference": "{reference_id}"}, "gives": "a review of the whole day: a cause only when an independent measurement supports it, otherwise what remains possible and what to measure"},
]


class ReferenceBody(RequestBody):
    title: str = Field(min_length=1, max_length=200)
    forecast_ids: list[uuid.UUID] = Field(min_length=2, max_length=30, description="Finished forecasts of healthy days")
    checked_by_note: str = Field(min_length=3, max_length=2000, description="Who found these days healthy, and how")


def _digest(doc: Any) -> str:
    return hashlib.sha256(json.dumps(doc, sort_keys=True).encode()).hexdigest()


def _twins(doc: dict) -> dict[str, str]:
    return {b["point"]: b["twin"] for b in doc["bindings"] if b["point"] in doc["targets"]}


def _basis_of(doc: dict) -> dict[str, Any]:
    """What a reference and a judged forecast must have in common, with the words for a refusal."""
    return {"the model": (doc["model"]["sha256"], doc["files"]["model.idf"]), "the weather mode": doc["config"]["weather"], "the EnergyPlus build": doc["engine"], "the targets and their model points": _twins(doc)}


def _graph_names(layout: dict, others: Any) -> dict[str, str]:
    """Name in another point table -> name in the graph, for the same EnergyPlus variable or actuator. The house has names of its own.
    others: (name, variable, key, actuator)."""
    mark = lambda variable, key, actuator: tuple(str(x).casefold() for x in (actuator or (variable, key)))
    mine = {mark(p.get("variable"), p.get("key"), p.get("actuator")): p["name"] for p in layout["points"] if p.get("variable") or p.get("actuator")}
    names = {p["name"] for p in layout["points"]}
    return {name: name if name in names else mine[mark(variable, key, actuator)] for name, variable, key, actuator in others
            if name in names or (variable or actuator) and mark(variable, key, actuator) in mine}


class _Run:
    """The newest step of a run, as drilldown asks for it."""

    quality = "good"

    def __init__(self, repo: Any, run_id: str, names: dict[str, str]):
        rows = [{**v, "point_name": names.get(v["point_name"], v["point_name"])} for v in repo.values(run_id, limit=10000)]
        self.by = {(v["source"], v["point_name"]): v for v in rows}
        self.ts = max((v["ts"] for v in rows if v["source"] == "engine"), default=None)
        self.asked = {names.get(n, n): (c["step_index"], v) for c in repo.commands(run_id) for n, v in c["values"].items()}

    def sample(self) -> dict[str, Any]:
        return {n: v["value"] for (source, n), v in self.by.items() if source == "engine"}

    def _first(self, source: str, names: list[str]) -> dict | None:
        return next((self.by[source, n] for n in names if (source, n) in self.by and self.by[source, n]["value"] is not None), None)

    def simulated(self, names: list[str], unit: str | None) -> dict[str, Any]:
        if v := self._first("engine", names):
            return drilldown.value(v["value"], unit, "simulated", v["point_name"], v["ts"], 0.0, "good")
        return drilldown.missing(unit, names[0], "this run has no value for this point", "a run whose engine reports this point")

    def measured(self, names: list[str], unit: str | None, what: str) -> dict[str, Any]:
        if v := self._first("measured", names):
            return drilldown.value(v["value"], unit, "measured", v["point_name"], v["ts"], None, v["quality"])
        return drilldown.missing(unit, names[0], "this run is a simulation and has no reading of this point", f"a {what} bound to {names[0]}")

    def command(self, name: str, unit: str | None) -> dict[str, Any]:
        none = lambda why: drilldown.missing(unit, name, why, "a command for this point")
        step, asked = self.asked.get(name, (None, None))
        as_command = lambda v: drilldown.value(v, unit, "command", name, None, None, "good")
        out = {"requested": as_command(asked) if asked is not None else none("no client asked for a value" if step is None else "a client gave the point back")}
        out["accepted"] = dict(out["requested"])
        for key, source in (("used", "engine"), ("applied", "applied")):
            v = self._first(source, [name])
            out[key] = drilldown.value(v["value"], unit, "simulated", name, v["ts"], 0.0, "good") if v else none("the engine reports no value")
        out["feedback"] = self.measured([name], unit, "feedback sensor")
        return out


class _Minute:
    """One stored minute of a forecast, as drilldown asks for it."""

    def __init__(self, doc: dict, record: dict, known: telemetry.Known):
        self.record, self.known = record, known
        self.ts, self.quality = record["target"], {"issued": "good"}.get(record["status"], record["status"])
        bound = [b for b in doc["bindings"] if b["status"] == "ok"]
        names = _graph_names(doc["graph"], [(b["twin"], b.get("variable"), b.get("node"), b.get("actuator")) for b in bound])
        self.targets = {names.get(b["twin"], b["twin"]): b["point"] for b in bound if b["point"] in record["predictions"]}
        self.sensors = {names.get(b["twin"], b["twin"]): b["point"] for b in bound if b["kind"] in ("observation", "feedback")}
        self.commands, self.applied = ({names.get(n, n): v for n, v in record[part].items()} for part in ("commands", "applied"))

    def sample(self) -> dict[str, Any]:
        return {twin: self.record["predictions"][p]["simulated"] for twin, p in self.targets.items()}

    def simulated(self, names: list[str], unit: str | None) -> dict[str, Any]:
        for n in names:
            if n in self.targets and (v := self.record["predictions"][self.targets[n]]["simulated"]) is not None:
                return drilldown.value(v, unit, "simulated", n, self.ts, 0.0, self.quality)
        return drilldown.missing(unit, names[0], "this forecast kept only the simulated values of its targets", f"a run, or a forecast with a sensor of {names[0]} among its targets")

    def measured(self, names: list[str], unit: str | None, what: str) -> dict[str, Any]:
        point = next((self.sensors[n] for n in names if n in self.sensors), None)
        if point is None:
            return drilldown.missing(unit, names[0], f"no sensor of the recording is bound to {' or '.join(names)}", f"a {what} bound to {names[0]} in the header of the recording")
        target = dt.datetime.fromisoformat(self.ts)
        if row := self.known.newest(point, target, target - forecast.STEP):
            return drilldown.value(row["value"], unit, "measured", point, forecast.iso(row["event"]), row["age_s"], "good", forecast.iso(row["receipt"]))
        return drilldown.missing(unit, point, _why_no_reading(self.known, point, target), f"a good reading of {point} in this minute")

    def command(self, name: str, unit: str | None) -> dict[str, Any]:
        c, applied = self.commands.get(name), self.applied.get(name)
        issue = dt.datetime.fromisoformat(self.record["issue_at"])
        none = lambda why: drilldown.missing(unit, name, why, "a command for this point in the recording")

        def told(v: Any, at: dict | None) -> dict[str, Any]:
            age = (issue - dt.datetime.fromisoformat(at["event"])).total_seconds() if at and at.get("event") else None
            return drilldown.value(v, unit, "command", (at or {}).get("point"), (at or {}).get("event"), age, "good", (at or {}).get("receipt"))
        if c is None:
            out = {k: none("the recording has no command for this point") for k in ("requested", "accepted", "used")}
        else:
            accepted = c.get("accepted")
            out = {"requested": told(c["requested"], c) if c["requested"] is not None else none(c.get("rule") or "no value"),
                   "accepted": told(accepted["value"], accepted) if accepted else none("no command is in force: " + str(c.get("rule"))),
                   "used": told(c["used"], accepted or c) if c["used"] is not None else none("the model decides: " + str(c.get("rule"))), "rule": c.get("rule")}
        out["applied"] = drilldown.value(applied, unit, "simulated", name, self.ts, 0.0, self.quality) if applied is not None else none("no actuator value was held")
        out["feedback"] = self.measured([name], unit, "feedback sensor")
        return out


def _why_no_reading(known: telemetry.Known, point: str, target: dt.datetime) -> str:
    bad = [e for e in known.order.get(point, ()) if target - forecast.STEP < e <= target]
    return str(known.at(point, bad[-1])["why"]) if bad else "no good reading in this minute"


def add_routes(app: FastAPI, adapter: Any, repo: Any, fail: Any, may_propose: Any, table_of: Any) -> None:
    store = object.__new__(forecast.Store)  # only reads; making a new Store would mark running forecasts as interrupted
    store.repo = repo
    with repo.lock:
        repo.db.execute("CREATE TABLE IF NOT EXISTS diagnosis_references (reference_id TEXT PRIMARY KEY, created_at TEXT, doc TEXT)")

    def forecast_of(key: Any) -> dict:
        try:
            return store.get(str(key))
        except KeyError as exc:
            raise fail(404, "not found", "no such forecast") from exc

    def reference_of(key: Any) -> dict:
        rows = repo._all("SELECT doc FROM diagnosis_references WHERE reference_id = ?", (str(key),))
        if not rows:
            raise fail(404, "not found", "no such reference")
        doc = json.loads(rows[0][0])
        if _digest({"points": doc["limits"]["points"], "days": doc["limits"]["days"], "chains": [f["chain"] for f in doc["forecasts"]]}) != doc["limits_sha256"]:
            raise fail(409, "conflict", "the stored limits of this reference do not fit their hash; name the healthy days again")
        return doc

    def newest(key: str) -> tuple[int, str]:
        rows = repo._all("SELECT k, chain FROM forecast_steps WHERE forecast_id = ? ORDER BY k DESC LIMIT 1", (key,))
        return (rows[0][0], rows[0][1]) if rows else (-1, "")

    @lru_cache(maxsize=4)
    def everything(trace_id: str, units: tuple) -> telemetry.Known:
        head, rows, _ = telemetry.parse_lines(store.trace(trace_id)[1])
        source = telemetry.MemorySource(head, rows)
        known = telemetry.Known(source.header, dict(units))
        known.accept(source.poll(FAR))
        return known

    def known_for(doc: dict) -> telemetry.Known:
        return everything(doc["trace_id"], tuple(sorted((b["point"], b["twin_unit"]) for b in doc["bindings"] if b["status"] == "ok")))

    def minutes_of(doc: dict, last: int) -> tuple[list[dict], detect.Day]:
        records = store.steps(doc["forecast_id"], 0, last + 1)
        if records and records[0].get("format") != forecast.FORMAT:
            raise fail(409, "conflict", "the stored minutes of this forecast are from an earlier version; start it again")
        return records, detect.day(records, known_for(doc), doc["bindings"])

    # --- references ----------------------------------------------------------------------------
    def summary(doc: dict) -> dict:
        days = len(doc["forecasts"])
        return {k: v for k, v in doc.items() if k != "limits"} | {"warning": None if days >= detect.FEW else
                f"Only {days} healthy days: a limit is the range of these days, so it may be too narrow or too wide. {detect.FEW} days or more, in several kinds of weather, are better."}

    @app.post("/api/diagnosis/references", tags=["diagnosis"], status_code=201, dependencies=[may_propose])
    def add_reference(body: ReferenceBody):
        """Name finished forecasts as healthy days. The limits are learned from them and do not change afterwards."""
        ids = [str(i) for i in body.forecast_ids]
        if len(set(ids)) != len(ids):
            raise fail(422, "invalid", "a forecast is named twice; at least two different healthy days are needed")
        docs, used, days = [forecast_of(i) for i in ids], [], []
        for doc in docs:
            key = doc["forecast_id"]
            if doc["state"] != "done":
                raise fail(409, "conflict", f"forecast {key} is not finished; it is {doc['state']}")
            for what, mine in _basis_of(doc).items():
                if mine != _basis_of(docs[0])[what]:
                    raise fail(409, "conflict", f"forecast {key} differs from the first one in {what}")
            done = doc["result"]
            share = done["withheld"] / max(1, done["issued"] + done["withheld"])
            if share > MOST_WITHHELD:
                raise fail(409, "conflict", f"forecast {key} has {share:.0%} of its minutes withheld, more than {MOST_WITHHELD:.0%}; it is no healthy day to learn from")
            last, chain = newest(key)
            used.append({"forecast_id": key, "chain": chain, "steps": last + 1, "first_issue_at": doc["first_issue_at"], "last_target": doc["last_target"], "origin": doc["origin"], "trace_sha256": doc["trace_sha256"], "withheld_share": round(share, 4)})
        if len({(u["trace_sha256"], u["first_issue_at"]) for u in used}) != len(used):
            raise fail(409, "conflict", "two of these forecasts are the same day of the same recording")
        for doc, u in zip(docs, used):
            days.append(minutes_of(doc, u["steps"] - 1)[1])
        normal = detect.learn(days)
        if not any(p["parts"] for p in normal["points"].values()):
            raise fail(409, "conflict", f"these days are too short: no mode of operation has {detect.WINDOW} means to learn from")
        content = {"title": body.title, "checked_by_note": body.checked_by_note, "forecasts": used, "model": docs[0]["model"], "model_file_sha256": docs[0]["files"]["model.idf"], "weather": docs[0]["config"]["weather"],
                   "engine": docs[0]["engine"], "targets": _twins(docs[0]), "limits": normal, "limits_sha256": _digest({"points": normal["points"], "days": normal["days"], "chains": [u["chain"] for u in used]})}
        key = str(uuid.uuid5(uuid.NAMESPACE_URL, _digest(content)))
        with repo._transaction():
            old = repo.db.execute("SELECT doc FROM diagnosis_references WHERE reference_id = ?", (key,)).fetchone()
            if old:
                return summary(json.loads(old[0]))
            if gone := [u["forecast_id"] for u in used if newest(u["forecast_id"]) != (u["steps"] - 1, u["chain"])]:
                raise fail(409, "conflict", f"forecast {gone[0]} was removed or changed while the limits were learned")
            if repo.db.execute("SELECT COUNT(*) FROM diagnosis_references").fetchone()[0] >= MOST_REFERENCES:
                raise fail(507, "storage full", f"there are already {MOST_REFERENCES} references")
            row = {"reference_id": key, "created_at": utc_now(), **content}
            repo.db.execute("INSERT INTO diagnosis_references VALUES (?, ?, ?)", (key, row["created_at"], json.dumps(row)))
        return summary(row)

    @app.get("/api/diagnosis/references", tags=["diagnosis"])
    def list_references():
        return {"references": [summary(json.loads(d)) for (d,) in repo._all("SELECT doc FROM diagnosis_references ORDER BY created_at, reference_id")]}

    @app.get("/api/diagnosis/references/{reference_id}", tags=["diagnosis"])
    def read_reference(reference_id: uuid.UUID):
        """With the learned limits: per point and mode of operation the usual difference, the limit and the outdoor range."""
        doc = reference_of(reference_id)
        return {**summary(doc), "limits": doc["limits"]}

    # --- judging -------------------------------------------------------------------------------
    @lru_cache(maxsize=8)
    def judged_cached(forecast_id: str, last: int, chain: str, reference_id: str) -> tuple:
        doc, normal = store.get(forecast_id), reference_of(reference_id)["limits"]
        records, day = minutes_of(doc, last)
        found = detect.detect(day, normal) if day["targets"] else {"events": [], "judged": {}, "limits": {}}
        return records, day, found, detect.retrospective_diagnosis(day, found)

    def judge(forecast_id: uuid.UUID, reference_id: uuid.UUID) -> tuple:
        began = time.perf_counter()
        doc, ref = forecast_of(forecast_id), reference_of(reference_id)
        same = {(u["trace_sha256"], u["first_issue_at"]) for u in ref["forecasts"]}
        if doc["forecast_id"] in [u["forecast_id"] for u in ref["forecasts"]] or (doc["trace_sha256"], doc["first_issue_at"]) in same:
            raise fail(409, "conflict", "this day is one of the healthy days of the reference; it can not judge itself")
        theirs = {"the model": (ref["model"]["sha256"], ref["model_file_sha256"]), "the weather mode": ref["weather"], "the EnergyPlus build": ref["engine"], "the targets and their model points": ref["targets"]}
        for what, mine in _basis_of(doc).items():
            if mine != theirs[what]:
                raise fail(409, "conflict", f"this forecast differs from the reference in {what}")
        last, chain = newest(doc["forecast_id"])
        hits = judged_cached.cache_info().hits
        records, day, found, causes = judged_cached(doc["forecast_id"], last, chain, ref["reference_id"])
        head = {"forecast_id": doc["forecast_id"], "reference": {"reference_id": ref["reference_id"], "limits_sha256": ref["limits_sha256"]}, "note": NOTE, "state": doc["state"], "stored_minutes": last + 1,
                "complete": doc["state"] == "done", "judged": found["judged"], "cached": judged_cached.cache_info().hits > hits, "computed_ms": round(1000 * (time.perf_counter() - began), 2)}
        return head, doc, ref, records, day, found, causes

    def excluded(records: dict, day: detect.Day, ref: dict, known: telemetry.Known, point: str, first: int, last: int, signs: dict) -> list[dict]:
        """The minutes of this stretch that were not judged for a point, joined where the reason is the same."""
        out: list[dict] = []
        few, told = min(detect.FEW, ref["limits"]["days"]), signs.get(point, {}).values()
        p, parts = day["points"][point], ref["limits"]["points"].get(point, {"parts": {}})["parts"]
        for i in range(first, last + 1):
            limits, c, target = parts.get(day["modes"][i]), day["outdoor"][i], day["targets"][i]
            record = records[target]
            if day["withheld"][i]:
                why = "withheld: " + "; ".join(record["why"])
            elif p["measured"][i] is None:
                why = _why_no_reading(known, point, dt.datetime.fromisoformat(target))
            elif p["simulated"][i] is None:
                why = "no simulated value"
            elif limits is None:
                why = f"no reference day had the mode of operation '{day['modes'][i]}'"
            elif limits["outdoor"] is not None and (c is None or not limits["outdoor"][0] - detect.WEATHER_ROOM <= c <= limits["outdoor"][1] + detect.WEATHER_ROOM):
                why = "outdoor temperature outside what the reference days had in this mode"
            elif not any(line[i] != "." for line in told):
                why = f"the stretch had just begun, or fewer than {few} healthy days had this case in such weather"
            else:
                continue
            if out and out[-1]["reason"] == why and out[-1]["to_minute"] == record["k"] - 1:
                out[-1].update(to_minute=record["k"], to=target)
            else:
                out.append({"point": point, "from_minute": record["k"], "to_minute": record["k"], "from": target, "to": target, "reason": why})
        return out

    def not_judged(doc: dict, ref: dict, records: dict, day: detect.Day, signs: dict) -> list[dict]:
        """For each point the minutes of the whole day that were not judged, by reason. No event there does not mean that all was well."""
        out = []
        for n in day["points"]:
            sums: dict[str, int] = {}
            for x in excluded(records, day, ref, known_for(doc), n, 0, len(day["targets"]) - 1, signs):
                sums[x["reason"]] = sums.get(x["reason"], 0) + x["to_minute"] - x["from_minute"] + 1
            if sums:
                out.append({"point": n, "minutes": sum(sums.values()), "reasons": [{"reason": r, "minutes": m} for r, m in sorted(sums.items(), key=lambda x: -x[1])[:3]]})
        return out

    def shown_event(e: dict, doc: dict, ref: dict, records: dict, day: detect.Day, signs: dict) -> dict:
        known, points = known_for(doc), e["point"].split(", ")
        at = lambda i: records[day["targets"][i]]
        bound = {b["point"]: b for b in doc["bindings"]}
        alarm = at(e["alarm"])
        readings, gone = [], []
        for n in points:
            for i in range(e["from"], e["alarm"] + 1):
                target = dt.datetime.fromisoformat(day["targets"][i])
                if row := known.newest(n, target, target - forecast.STEP):
                    readings.append({"point": n, "minute": at(i)["k"], "target": day["targets"][i], "value": row["value"], "unit": bound[n]["twin_unit"], "simulated": day["points"][n]["simulated"][i],
                                     "event": forecast.iso(row["event"]), "receipt": forecast.iso(row["receipt"]), **({"receipt_assumed": True} if row.get("receipt_assumed") else {})})
            gone += excluded(records, day, ref, known, n, max(0, e["from"] - AROUND), max(e["end"], e["alarm"]), signs)
        union = lambda key: sorted({x for n in points for x in bound[n][key]})
        return {"id": e["id"], "point": e["point"], "kind": e["kind"], "test": e["test"], "since": day["targets"][e["since"]], "since_minute": at(e["since"])["k"], **({"receipt_assumed": True} if e.get("receipt_assumed") else {}), "sign": e["sign"], "largest": e["largest"], "limit": e["limit"],
                "from": day["targets"][e["from"]], "from_minute": at(e["from"])["k"], "alarm": day["targets"][e["alarm"]], "alarm_minute": alarm["k"], "alarm_at": e["alarm_at"],
                "end": day["targets"][e["end"]], "closed": e["closed"], "closed_at": None if e["closed_at"] is None else day["targets"][e["closed_at"]],
                "links": {"forecast_id": doc["forecast_id"], "chain": alarm["chain"], "evidence": f"/api/forecasts/{doc['forecast_id']}/steps/{alarm['k']}", "model": {k: doc["model"].get(k) for k in ("sha256", "version_id", "revision")},
                          "weather": {"file_sha256": doc["files"]["weather.epw"], "observed": {n: {k: w[k] for k in ("point", "event", "receipt", "value", "rule") if k in w} for n, w in alarm["weather"].items() if "point" in w}},
                          "zones": union("zones"), "equipment": union("equipment")},
                "readings": readings, "excluded": gone,
                "basis": {"status": "issued", "claim": doc["claim"], "claim_condition": doc.get("claim_condition"), "origin": doc["origin"], "availability": doc["availability"]}}

    @app.get("/api/forecasts/{forecast_id}/events", tags=["diagnosis"])
    def forecast_events(forecast_id: uuid.UUID, reference: uuid.UUID, limit: int = Query(20, ge=1, le=100), cursor: Optional[str] = Query(None, max_length=600)):
        """Deviations from the healthy days, in the order of their alarm. What is said of a minute uses nothing later, so a running forecast
        gives the same events later; end, largest and closed follow an event until it closes."""
        head, doc, ref, records, day, found, _ = judge(forecast_id, reference)
        events = sorted(found["events"], key=lambda e: (day["targets"][e["alarm"]], e["id"]))
        owner = [head["forecast_id"], head["reference"]["reference_id"]]
        if cursor:
            try:
                *of, when, last = json.loads(base64.urlsafe_b64decode(cursor.encode()))
                if of != owner:
                    raise ValueError("another list")
                events = [e for e in events if (day["targets"][e["alarm"]], e["id"]) > (str(when), str(last))]
            except (ValueError, TypeError) as exc:
                raise fail(422, "invalid", "this cursor is not one of this list; leave it out to start at the beginning") from exc
        page = events[:limit]
        after = base64.urlsafe_b64encode(json.dumps([*owner, day["targets"][page[-1]["alarm"]], page[-1]["id"]]).encode()).decode() if len(events) > limit else None
        by_target = {r["target"]: r for r in records}
        return {**head, "events": [shown_event(e, doc, ref, by_target, day, found["signs"]) for e in page], "next_cursor": after, **({} if cursor else {"not_judged": not_judged(doc, ref, by_target, day, found["signs"])})}

    @app.get("/api/forecasts/{forecast_id}/diagnosis", tags=["diagnosis"])
    def forecast_diagnosis(forecast_id: uuid.UUID, reference: uuid.UUID):
        """A review of all stored minutes, so no alarm: what the measurements support, or what they can not tell apart."""
        head, doc, _, _, day, found, causes = judge(forecast_id, reference)
        bound = {b["point"]: b for b in doc["bindings"]}
        alarmed = {n for e in found["events"] for n in e["point"].split(", ")}
        out = [{"cause": c["cause"], "points": c["points"], "event_ids": c["event_ids"], "evidence": c["evidence"], "why": c["why"], "possible": c["possible"], "next_measurement": c["measure"] or None, "decided_at": c["decided_at"],
                "witnesses": [{"point": n, "evidence": c["evidence"][n], "has_event": n in alarmed, "zones": bound[n]["zones"], "equipment": bound[n]["equipment"]} for n in c["evidence"]]} for c in causes]
        arrived = [a for p in day["points"].values() for a in p["arrived"] if a]
        decided = max(map(dt.datetime.fromisoformat, [*day["targets"][-1:], *arrived])).isoformat() if day["targets"] else None
        return {**head, "kind": "retrospective", "decided_at": decided, "diagnoses": out}

    # --- equipment -----------------------------------------------------------------------------
    def walk(layout: dict, equipment_id: str, reader: Any, where: str) -> dict:
        try:
            return drilldown.view(layout, equipment_id, reader)
        except KeyError as exc:
            raise fail(404, "not found", f"no such equipment or zone; {where} lists them") from exc

    @app.get("/api/forecasts/{forecast_id}/equipment/{equipment_id}", tags=["diagnosis"])
    def forecast_equipment(forecast_id: uuid.UUID, equipment_id: str, k: Optional[int] = Query(None, ge=0, le=10_000_000)):
        """One piece of equipment or a zone at one stored minute, by default the newest one."""
        doc = forecast_of(forecast_id)
        rows = store.steps(doc["forecast_id"], newest(doc["forecast_id"])[0] if k is None else k, 1)
        if not rows or k is not None and rows[0]["k"] != k:
            raise fail(404, "not found", "no such stored minute")
        r = rows[0]
        out = walk(doc["graph"], equipment_id, _Minute(doc, r, known_for(doc)), f"GET /api/forecasts/{doc['forecast_id']}/graph")
        return {"forecast_id": doc["forecast_id"], "minute": r["k"], "issue_at": r["issue_at"], "target": r["target"], "status": r["status"], "origin": doc["origin"], **out}

    @lru_cache(maxsize=4)
    def layout_of(run_id: str, sha: str) -> dict:
        return graph.build(idf.Model(model_workspace.resolve(f"run:{run_id}").text, idf.schema(adapter.root)))

    @app.get("/api/runs/{run_id}/equipment/{equipment_id}", tags=["diagnosis"])
    def run_equipment(run_id: uuid.UUID, equipment_id: str):
        """One piece of equipment or a zone of a run, at its newest step."""
        run = repo.run(str(run_id))
        if run is None:
            raise fail(404, "not found", "no such run")
        if not hasattr(adapter, "prepare"):
            raise fail(501, "not supported", "this engine does not read EnergyPlus models")
        layout, table = layout_of(run["run_id"], run.get("model_sha256")), table_of(run["run_id"])
        reader = _Run(repo, run["run_id"], _graph_names(layout, [(n, p.get("variable"), p.get("key"), p.get("actuator")) for n, p in table.points.items()] if table else []))
        out = walk(layout, equipment_id, reader, "GET /api/model/graph")
        return {"run_id": run["run_id"], "step_index": run["step_index"], "ts": reader.ts, **out}
