"""Routes for calibration with bills: keep the bills, name the holdout, plan, fit, and make a candidate. Nothing here publishes a model.

Bills and plans never change after they are stored. What a job finds is added beside them. A fit is one passage for one plan, and only it
opens the holdout.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import threading
import uuid
import zlib
from typing import Any, Literal, Optional, Union

from fastapi import FastAPI, Query
from pydantic import Field

from . import bills, calibration_plan as cal, experiments, idf, imports, model_workspace, validate
from .api_models import VERSION, resolver
from .body import RequestBody
from .store import utc_now

MOST = 500  # bill sets, and plans. Nothing is deleted to make room, because a plan is evidence
OPEN = ("queued", "running")
IMMUTABLE = "SELECT RAISE(ABORT, 'stored bills and plans do not change')"


class HeatingValue(RequestBody):
    value: float = Field(gt=0)
    unit: Literal["kWh/m3", "MJ/m3", "Btu/ft3"]
    basis: Literal["higher", "lower"] = Field(description="EnergyPlus and most North American suppliers count by the higher heating value")


class Record(RequestBody):
    meter: str = Field(min_length=1, max_length=80)
    fuel: Literal["electricity", "natural_gas"]
    start: str = Field(max_length=10, description="Day of the reading at the begin, YYYY-MM-DD")
    end: str = Field(max_length=10, description="Day of the next reading. It is not part of this bill")
    value: float
    unit: Literal["kWh", "MWh", "therm", "ccf", "MMBtu", "GJ", "m3"]
    estimated: bool = Field(False, description="The supplier estimated the reading at the end")
    heating_value: Optional[HeatingValue] = Field(None, description="Of this record, when it differs from the one for all")


class WeatherOf(RequestBody):
    import_id: Optional[uuid.UUID] = Field(None, description="Import whose weather file belongs to these bills")
    version: Optional[str] = Field(None, max_length=80, description=f"Or the weather file of {VERSION}")
    kind: Literal["actual", "typical"] = Field(description="actual: measured in the year of the bills. typical: joined from several years")
    years: Optional[list[int]] = Field(None, max_length=20, description="For a typical file: the years it stands for. Left out: every year of the bills")


class BillsBody(RequestBody):
    title: str = Field("", max_length=200)
    tz: str = Field(max_length=60, description="IANA name of the building's clock. A reading is taken at its midnight")
    origin: Literal["synthetic", "measured"]
    evidence: str = Field(min_length=1, max_length=2000, description="Where the numbers come from, for example the supplier and who copied them")
    records: list[Record] = Field(min_length=1, max_length=bills.MAX_RECORDS)
    weather: Union[WeatherOf, list[WeatherOf]] = Field(description="One entry, or one for each year")
    heating_value: Optional[HeatingValue] = Field(None, description="Needed for ccf and m3")
    add_meters: bool = Field(False, description="Several meters of one fuel add up to the building")
    join_estimated: bool = Field(False, description="Count an estimated bill together with the next real reading, as one longer bill")


class Holdout(RequestBody):
    start: Optional[str] = Field(None, max_length=10, description="Every bill that begins on or after this day")
    observations: Optional[list[str]] = Field(None, max_length=bills.MAX_RECORDS, description="Or the ids of observations of the bills")


class Fault(RequestBody):
    start: str = Field(max_length=10)
    end: str = Field(max_length=10, description="First day after it")
    reason: str = Field(min_length=1, max_length=500)
    fuel: Optional[Literal["electricity", "natural_gas"]] = None


class Open(RequestBody):
    id: str = Field(max_length=40, description=", ".join(cal.CATALOG))
    low: Optional[float] = None
    high: Optional[float] = None
    prior: Optional[float] = Field(None, description="What you expect. Left out: the value in the model")
    prior_sd: Optional[float] = Field(None, gt=0)
    known: bool = Field(False, description="Measured or audited, so it keeps the value of the model")
    evidence: str = Field("", max_length=500)


class PlanBody(RequestBody):
    bills_id: uuid.UUID
    version: str = Field("active", max_length=80, description=VERSION)
    holdout: Holdout
    schedules_known: bool = Field(description="Whether the operating hours in the model were read from the building")
    parameters: list[Open] = Field([], max_length=len(cal.CATALOG), description="Bounds, expectation or knowledge. What is left out gets assumed bounds, and they are marked as assumed")
    exclude: list[Fault] = Field([], max_length=100, description="Intervals with a known fault. The model stays a model of the healthy building")
    bill_uncertainty: float = Field(cal.ENERGY, ge=0.005, le=0.5, description="Of one bill, model error included, as a share of the usual use in as many days")
    steps_per_hour: Optional[int] = Field(None, ge=4, le=60, description="Coarser step for all simulations of this plan alike, to save time. Left out, or finer than the model: the step of the model. It is never fitted")


class CandidateBody(RequestBody):
    note: str = Field("", max_length=200)
    on_current: bool = Field(False, description="Base the candidate on the model that is active now, although it is another one than when the plan was made")


class Stale(Exception):
    """Another attempt took the place of this one, or it has ended."""


class Store:
    """Bills, plans and fits in the database of the runs. doc is written once; state, answer and error belong to the job."""

    def __init__(self, repo: Any):
        self.repo = repo
        with repo._transaction():
            for sql in ("CREATE TABLE IF NOT EXISTS calibration_bills (id TEXT PRIMARY KEY, created_at TEXT, sha256 TEXT UNIQUE, doc TEXT)",
                        "CREATE TABLE IF NOT EXISTS calibration_jobs (id TEXT PRIMARY KEY, kind TEXT, parent TEXT, created_at TEXT, doc TEXT, state TEXT, attempt TEXT, cancel INTEGER NOT NULL DEFAULT 0, error TEXT, answer TEXT, candidate TEXT)",
                        "CREATE UNIQUE INDEX IF NOT EXISTS one_fit_for_a_plan ON calibration_jobs (parent) WHERE kind = 'fit'",
                        "CREATE TABLE IF NOT EXISTS calibration_files (sha256 TEXT PRIMARY KEY, data BLOB)",
                        "CREATE TABLE IF NOT EXISTS calibration_sums (key TEXT PRIMARY KEY, doc TEXT)",
                        f"CREATE TRIGGER IF NOT EXISTS calibration_bills_stay BEFORE UPDATE ON calibration_bills BEGIN {IMMUTABLE}; END",
                        f"CREATE TRIGGER IF NOT EXISTS calibration_plans_stay BEFORE UPDATE OF id, kind, parent, created_at, doc ON calibration_jobs BEGIN {IMMUTABLE}; END",
                        f"CREATE TRIGGER IF NOT EXISTS calibration_answers_stay BEFORE UPDATE OF answer ON calibration_jobs WHEN OLD.answer IS NOT NULL BEGIN {IMMUTABLE}; END"):
                repo.db.execute(sql)
            repo.db.execute("UPDATE calibration_jobs SET state = CASE WHEN cancel THEN 'cancelled' ELSE 'interrupted' END, attempt = NULL, error = CASE WHEN cancel THEN NULL ELSE 'the server stopped; resume continues it' END WHERE state IN ('queued', 'running')")

    # files and sums
    def put(self, data: bytes) -> str:
        sha = hashlib.sha256(data).hexdigest()
        self.repo._all("INSERT OR IGNORE INTO calibration_files VALUES (?, ?)", (sha, zlib.compress(data)))
        return sha

    def file(self, sha: str) -> bytes:
        data = zlib.decompress(self.repo._all("SELECT data FROM calibration_files WHERE sha256 = ?", (sha,))[0][0])
        if hashlib.sha256(data).hexdigest() != sha:
            raise RuntimeError("a stored input of this calibration is damaged")
        return data

    def get(self, key: str) -> list[float] | None:
        rows = self.repo._all("SELECT doc FROM calibration_sums WHERE key = ?", (key,))
        return json.loads(rows[0][0]) if rows else None

    def put_sums(self, key: str, values: list[float]) -> None:
        self.repo._all("INSERT OR IGNORE INTO calibration_sums VALUES (?, ?)", (key, json.dumps(values)))

    # bills
    def add_bills(self, doc: dict[str, Any], sha: str, files: list[bytes]) -> dict[str, Any]:
        with self.repo._transaction():
            if old := self.repo._all("SELECT id FROM calibration_bills WHERE sha256 = ?", (sha,)):
                return {**self.bills(old[0][0]), "already_stored": True}
            for data in files:
                self.put(data)
            row = {"bills_id": str(uuid.uuid4()), "created_at": utc_now(), "sha256": sha, **doc}
            self.repo.db.execute("INSERT INTO calibration_bills VALUES (?, ?, ?, ?)", (row["bills_id"], row["created_at"], sha, json.dumps(row)))
            return row

    def bills(self, key: str) -> dict[str, Any]:
        rows = self.repo._all("SELECT doc FROM calibration_bills WHERE id = ?", (key,))
        if not rows:
            raise KeyError("no such bills")
        return json.loads(rows[0][0])

    def all_bills(self) -> list[dict[str, Any]]:
        return [json.loads(d) for (d,) in self.repo._all("SELECT doc FROM calibration_bills ORDER BY rowid")]

    def count(self, table: str) -> int:
        return self.repo._all(f"SELECT COUNT(*) FROM {table}")[0][0]

    # jobs
    def add_job(self, kind: str, parent: str, doc: dict[str, Any], attempt: str, files: list[bytes] = ()) -> dict[str, Any]:
        with self.repo._transaction():
            for data in files:
                self.put(data)
            row = {f"{kind}_id": str(uuid.uuid4()), "created_at": utc_now(), **doc}
            self.repo.db.execute("INSERT INTO calibration_jobs (id, kind, parent, created_at, doc, state, attempt) VALUES (?, ?, ?, ?, ?, 'queued', ?)", (row[f"{kind}_id"], kind, parent, row["created_at"], json.dumps(row), attempt))
            return row

    def job(self, key: str, kind: str) -> dict[str, Any]:
        rows = self.repo._all("SELECT doc, state, attempt, cancel, error, answer, candidate FROM calibration_jobs WHERE id = ? AND kind = ?", (key, kind))
        if not rows:
            raise KeyError(f"no such {kind}")
        doc, state, attempt, cancel, error, answer, candidate = rows[0]
        return {**json.loads(doc), "state": state, "attempt": attempt, "cancel": bool(cancel), "error": error, "answer": json.loads(answer) if answer else None, "candidate_id": candidate}

    def jobs(self, kind: str) -> list[dict[str, Any]]:
        return [self.job(key, kind) for (key,) in self.repo._all("SELECT id FROM calibration_jobs WHERE kind = ? ORDER BY rowid", (kind,))]

    def fit_of(self, plan_id: str) -> dict[str, Any] | None:
        rows = self.repo._all("SELECT id FROM calibration_jobs WHERE kind = 'fit' AND parent = ?", (plan_id,))
        return self.job(rows[0][0], "fit") if rows else None

    def reopen(self, key: str, attempt: str) -> None:
        with self.repo._transaction():
            if self.repo.db.execute("UPDATE calibration_jobs SET state = 'queued', attempt = ?, cancel = 0, error = NULL WHERE id = ? AND attempt IS NULL AND state IN ('interrupted', 'cancelled', 'failed')", (attempt, key)).rowcount != 1:
                raise Stale("it is not stopped")

    def step(self, key: str, attempt: str, state: str, error: str | None = None, answer: Any = None) -> None:
        """Only the attempt that is open may write. A stop that was asked for is 'cancelled', any other one 'interrupted'."""
        with self.repo._transaction():
            rows = self.repo._all("SELECT cancel FROM calibration_jobs WHERE id = ? AND attempt = ?", (key, attempt))
            if not rows:
                raise Stale("this attempt was replaced or has ended")
            if state == "interrupted":
                state, error = ("cancelled", None) if rows[0][0] else (state, error or "it was stopped before its end; resume continues it")
            self.repo.db.execute("UPDATE calibration_jobs SET state = ?, error = ?, attempt = ? WHERE id = ?", (state, error, attempt if state in OPEN else None, key))
            if answer is not None:
                self.repo.db.execute("UPDATE calibration_jobs SET answer = ? WHERE id = ?", (json.dumps(answer), key))

    def ask_cancel(self, key: str) -> None:
        self.repo._all("UPDATE calibration_jobs SET cancel = 1 WHERE id = ? AND attempt IS NOT NULL", (key,))

    def set_candidate(self, key: str, candidate: str) -> None:
        self.repo._all("UPDATE calibration_jobs SET candidate = ? WHERE id = ?", (candidate, key))

    def seen(self, plan: dict[str, Any]) -> list[dict[str, Any]]:
        """Finished fits of other plans that already used or scored bills of the days of this holdout, in whatever unit, split or value they came."""
        own = [o for o in plan["split"] if o["use"] == "holdout"]
        shares = lambda a, b: a["fuel"] == b["fuel"] and a["start"] < b["end"] and b["start"] < a["end"]
        same = lambda a, b: (a["start"], a["end"]) == (b["start"], b["end"]) and math.isclose(a["kwh"], b["kwh"], rel_tol=1e-6, abs_tol=1e-3)
        out = []
        for f in self.jobs("fit"):
            if f["state"] != "done" or f["plan_id"] == plan.get("plan_id"):
                continue
            other = self.job(f["plan_id"], "plan")
            for use, word in (("holdout", "scored as holdout"), ("fit", "used for fitting")):
                theirs = [o for o in other["split"] if o["use"] == use]
                if common := [o for o in own if any(shares(o, t) for t in theirs)]:
                    out.append({"plan_id": f["plan_id"], "how": word, "observations": [o["id"] for o in common], "same_values": all(any(same(o, t) for t in theirs) for o in common)})
        return out


class Sums:
    """The part of the store that a bench may use."""

    def __init__(self, store: Store):
        self.get, self.put = store.get, store.put_sums


def add_routes(app: FastAPI, adapter: Any, revisions: Any, repo: Any, lab: experiments.Lab, fail: Any, may_propose: Any) -> None:
    store = Store(repo)
    pick = resolver(fail)
    able = hasattr(adapter, "prepare")
    alive: set[str] = set()  # attempts that are in the queue or in the engine of this process
    starting = threading.RLock()  # for requests that start, resume or cancel; the worker never takes it

    def find(kind: str, key: Any) -> dict[str, Any]:
        try:
            return store.bills(str(key)) if kind == "bills" else store.job(str(key), kind)
        except KeyError as exc:
            raise fail(404, "not found", str(exc).strip("'\"")) from exc

    def room(table: str) -> None:
        if store.count(table) >= MOST:
            raise fail(507, "storage full", f"{MOST} are stored already")

    def schema() -> idf.Schema:
        sch = idf.schema(adapter.root) if able else None
        if sch is None:
            raise fail(501, "not supported", "this engine does not read EnergyPlus models")
        return sch

    # --- where to begin ------------------------------------------------------------------------
    @app.get("/api/calibration/start", tags=["calibration"])
    def calibration_start(version: str = Query("active", max_length=80, description=VERSION)):
        """Whether this model comes with a calibration that has to be checked first, or was never compared with a building, and the next call. Only from what is stored."""
        snap = pick(version)
        return {**snap.identity(), **entry(snap)}

    def entry(snap: Any) -> dict[str, Any]:
        same = [d for d in revisions.imports() if d["sha256"] == snap.sha256]
        claimed = next((d for d in reversed(same) if d["kind"] == "calibrated"), None)
        facts: dict[str, Any] = {"imports": [{"import_id": d["id"], "kind": d["kind"], "calibration": d["calibration"]["status"], "weather_file": d["weather_file"], "evidence": [n for n in d["files"] if n not in (d["model_file"], d["weather_file"], d.get("converted_file"))]} for d in same],
                                 "score": model_workspace.score_of(snap, adapter)["status"]}
        plans = [p for p in store.jobs("plan") if p["model"]["sha256"] == snap.sha256]
        sets = store.all_bills()
        facts |= {"plans": [{"plan_id": p["plan_id"], "state": p["state"]} for p in plans], "bills": [{"bills_id": b["bills_id"], "title": b["title"], "origin": b["origin"]} for b in sets]}
        path = "calibrated import" if claimed else "fresh model"
        if claimed and claimed["calibration"]["status"] in ("none", "declared"):
            evidence = facts["imports"][same.index(claimed)]["evidence"]
            why = "the supplier says that this model is calibrated, and this server has not repeated it" + ("" if evidence else ". No file of the import shows the measured data, so ask for it")
            step = {"call": f"POST /api/model/imports/{claimed['id']}/verify-calibration", "body": {"monthly_kwh": "twelve measured values of the calibrated year, January to December", "fuel": "electricity", "parameters": 1}, "why": why}
        elif plans:
            step = _after(plans[-1])
        elif sets:
            step = {"call": "POST /api/calibration/plans", "body": {"bills_id": sets[-1]["bills_id"], "version": snap.selector, "holdout": {"start": "first day of the bills that the fit must not see"}, "schedules_known": "true or false"}, "why": "bills are stored; name the holdout before anything is fitted. Check that they belong to this building"}
        else:
            step = {"call": "POST /api/calibration/bills", "body": {"tz": "IANA name", "origin": "measured", "evidence": "who read what", "records": "list of bills", "weather": {"import_id": "import with the weather of these years", "kind": "actual"}}, "why": "no bills are stored"}
        if claimed and claimed["calibration"]["status"] == "not_reproduced":
            step["why"] = "the claimed calibration was not reproduced here, so treat the model as one that was never fitted; " + step["why"]
        return {"path": path, "facts": facts, "next": step, "statement": cal.STATEMENT}

    def _after(plan: dict[str, Any]) -> dict[str, Any]:
        key = plan["plan_id"]
        if plan["state"] in OPEN:
            return {"call": f"GET /api/calibration/plans/{key}", "why": "the plan is being computed"}
        if plan["state"] != "done":
            return {"call": f"POST /api/calibration/plans/{key}/resume", "why": f"the plan is {plan['state']}"}
        if not plan["answer"]["fit"]:
            return {"call": f"GET /api/calibration/plans/{key}", "why": "the bills determine no parameter; the reasons are in the plan. A new measurement is needed, not a fit"}
        done = store.fit_of(key)
        if done is None:
            return {"call": f"POST /api/calibration/plans/{key}/fit", "why": f"the plan allows {', '.join(plan['answer']['fit'])}"}
        if done["state"] in OPEN:
            return {"call": f"GET /api/calibration/fits/{done['fit_id']}", "why": "the fit is running"}
        if done["state"] != "done":
            return {"call": f"POST /api/calibration/fits/{done['fit_id']}/resume", "why": f"the fit is {done['state']}"}
        if done["candidate_id"] and any(c["id"] == done["candidate_id"] for c in model_workspace.ensure_baseline().candidates()):
            return {"call": f"POST /api/model/candidates/{done['candidate_id']}/check", "why": "the result is a candidate; check it before anybody decides to publish it"}
        return {"call": f"GET /api/calibration/fits/{done['fit_id']}", "why": ("its candidate was published or discarded. " if done["candidate_id"] else "") + "read the holdout score and the warnings. Then POST /api/calibration/fits/{fit_id}/candidate makes a candidate"}

    # --- bills ---------------------------------------------------------------------------------
    @app.post("/api/calibration/bills", tags=["calibration"], status_code=201, dependencies=[may_propose])
    def add_bills(body: BillsBody):
        """Keep bills for good, in kWh and with everything that is odd about them. A record that can not be used is named and left out. The same content is stored once."""
        room("calibration_bills")
        given = body.model_dump(mode="json")
        try:
            found = bills.read(given)
            needed = sorted({int(o[k][:4]) for o in found["observations"] for k in ("start", "end") if not (k == "end" and o[k].endswith("-01-01"))})
            weather, files, notes = _weather(body, needed)
        except ValueError as exc:
            raise fail(422, "invalid", str(exc)) from exc
        offsets = {w["utc_offset_h"] for w in weather}
        if len(offsets) > 1:
            raise fail(422, "invalid", "the weather files have different time zones, so they are not of one place")
        apart = sorted({h for w in weather for h in bills.standard_offsets(body.tz, w["years"])} - {w["utc_offset_h"] for w in weather})
        if apart and max(abs(h - o) for h in apart for o in offsets) > 1:
            notes.append(bills.finding("other-time-zone", f"the standard time of {body.tz} is UTC{apart[0]:+g} h and that of the weather UTC{min(offsets):+g} h, so bills and weather may be of different places"))
        years = {y: w for w in weather for y in w["years"]}
        for o in found["observations"]:
            o["simulated_years"], lost = bills.coverage(o["start"], o["end"], body.tz, years)
            if lost and o["usable"]:
                notes.append(bills.finding("no-weather", f"{o['id']}: {lost}", o["records"]))
        if body.origin == "synthetic":
            notes.append(bills.finding("synthetic", "these bills are made, not measured. They can test the method and say nothing about a building", (), "info"))
        content = {**given, "weather": [{k: w[k] for k in ("sha256", "kind", "years")} for w in weather]}
        doc = {"title": body.title, "tz": body.tz, "origin": body.origin, "evidence": body.evidence, "weather": weather, "records": found["rows"], "observations": found["observations"], "findings": [*found["findings"], *notes],
               "usable": sum(o["usable"] for o in found["observations"]), "as_sent": given}
        return store.add_bills(doc, bills.digest(content), files)

    def _weather(body: BillsBody, needed: list[int]) -> tuple[list[dict[str, Any]], list[bytes], list[dict[str, Any]]]:
        out, files, notes, taken = [], [], [], set()
        for w in body.weather if isinstance(body.weather, list) else [body.weather]:
            if (w.import_id is None) == (w.version is None):
                raise ValueError("name the weather either by import_id or by version")
            if w.import_id:
                try:
                    doc = revisions.imported(str(w.import_id))
                except KeyError as exc:
                    raise fail(404, "not found", "no such import") from exc
                if not doc["weather_file"]:
                    raise ValueError(f"the import {w.import_id} has no weather file")
                data, name = revisions.import_file(str(w.import_id), doc["weather_file"]), doc["weather_file"]
            else:
                snap = pick(w.version)
                if not snap.weather_known or snap.weather is None and not hasattr(adapter, "weather"):
                    raise ValueError(f"the weather file of {w.version} is not known")
                data, name = snap.weather_bytes(adapter), f"the weather of {w.version}"
            facts, problems = imports.weather(name, data)
            if facts is None:
                raise ValueError(problems[0]["message"])
            years, more = bills.weather_years(facts, w.kind, w.years, needed, name)
            if twice := taken & set(years):
                raise ValueError(f"two weather files for {', '.join(map(str, sorted(twice)))}")
            taken |= set(years)
            notes += more
            files.append(data)
            out.append({"source": f"import:{w.import_id}" if w.import_id else w.version, "sha256": hashlib.sha256(data).hexdigest(), "kind": w.kind, "years": years, "city": facts["city"], "utc_offset_h": facts["utc_offset_h"], "hours": facts["hours"], "missing": facts["missing"]})
        return out, files, notes

    @app.get("/api/calibration/bills", tags=["calibration"])
    def list_bills():
        return {"bills": [{k: b[k] for k in ("bills_id", "created_at", "sha256", "title", "origin", "tz", "usable")} | {"observations": len(b["observations"])} for b in store.all_bills()]}

    @app.get("/api/calibration/bills/{bills_id}", tags=["calibration"])
    def read_bills(bills_id: uuid.UUID):
        """Records with their conversion, observations with their use for a plan, and findings."""
        return find("bills", bills_id)

    # --- plans ---------------------------------------------------------------------------------
    @app.post("/api/calibration/plans", tags=["calibration"], status_code=202, dependencies=[may_propose])
    def add_plan(body: PlanBody):
        """Name the holdout, then ask in the background which parameters the other bills determine. The plan can not be changed later; make a new one."""
        sch = schema()
        room("calibration_jobs")
        kept, snap = find("bills", body.bills_id), pick(body.version)
        years = {y: w for w in kept["weather"] for y in w["years"]}
        typical = any(w["kind"] == "typical" for w in kept["weather"])
        try:
            validate.require_safe(snap.text)
            rows = cal.split(kept["observations"], body.holdout.model_dump(), [f.model_dump() for f in body.exclude], lambda o: bills.coverage(o["start"], o["end"], kept["tz"], years)[1])
            m = idf.Model(snap.text, sch)
            more = {"infiltration": "the weather is typical and not that of the measured bills, so a difference in the weather would be taken for leakage"} if typical and kept["origin"] == "measured" else {}
            parameters = cal.candidates(m, [p.model_dump() for p in body.parameters], body.schedules_known, more)
        except (ValueError, KeyError) as exc:
            raise fail(422, "invalid", str(exc).strip("'\"")) from exc
        step = m.one("Timestep")
        own = int(idf.number(step.get(0, "6")) or 6) if step else 6
        fuels = {r["fuel"] for r in rows if r["use"] == "fit"}
        notes = cal.remarks(rows)
        if typical:
            notes.append("the weather is typical, not of the time of the bills")
        if not body.schedules_known:
            notes.append("the operating hours are not known. A fitted density then means density times hours, not the installed power")
        if any("autosize" == v.casefold() for i in m.items for v in i.fields):
            notes.append("the model has autosized equipment, so its size changes with every value that is tried. Give the installed sizes first")
        if "natural_gas" not in fuels and any("gas" in v.casefold() for i in m.items for v in i.fields[:3] if i.kind.casefold() in ("coil:heating:fuel", "boiler:hotwater")):
            notes.append("the model heats with gas and no gas bill is used for fitting")
        doc = {"bills_id": kept["bills_id"], "bills_sha256": kept["sha256"], "origin": kept["origin"], "tz": kept["tz"], "model": snap.identity(), "token": snap.token, "weather": kept["weather"], "asked": body.model_dump(mode="json"), "split": rows,
               "observations": {u: sum(r["use"] == u for r in rows) for u in ("fit", "holdout", "excluded")}, "parameters": parameters, "steps_per_hour": cal.steps_used(body.steps_per_hour, own), "model_steps_per_hour": own, "engine": adapter.build(), "entry": entry(snap),
               "warnings": notes, "statement": cal.STATEMENT}
        doc["holdout_seen_before"] = store.seen(doc)
        files = [snap.text.encode("utf-8"), *([snap.weather] if snap.weather is not None else [])]
        return start("plan", lambda attempt: store.add_job("plan", kept["bills_id"], doc, attempt, files))

    def bench(plan: dict[str, Any], stop: Any, progress: Any, uses: tuple[str, ...]) -> cal.Bench:
        """A bench with the weather of the years that these bills need, and no other."""
        need = {y for r in plan["split"] if r["use"] in uses for y in bills.coverage(r["start"], r["end"], plan["tz"], {y: w for w in plan["weather"] for y in w["years"]})[0]}
        years = {y: {"weather": store.file(w["sha256"]), "utc_offset_h": w["utc_offset_h"]} for w in plan["weather"] for y in w["years"] if y in need}
        return cal.Bench(store.file(plan["model"]["sha256"]).decode("utf-8"), schema(), adapter, years, plan["tz"], plan["steps_per_hour"] if plan["steps_per_hour"] != plan["model_steps_per_hour"] else None, lab.workers, stop, progress, Sums(store))

    def the_plan(plan: dict[str, Any], stop: Any, progress: Any) -> dict[str, Any]:
        used = [r for r in plan["split"] if r["use"] == "fit"]
        b = bench(plan, stop, progress, ("fit",))
        out = cal.study_plan(plan["parameters"], used, b, plan["asked"]["bill_uncertainty"], plan["model_steps_per_hour"])
        out |= {"simulations": b.simulations, "from_store": b.reused, "seconds_per_simulated_year": round(sum(b.seconds) / len(b.seconds), 1) if b.seconds else None}
        return out

    def the_fit(doc: dict[str, Any], stop: Any, progress: Any) -> dict[str, Any]:
        plan = store.job(doc["plan_id"], "plan")
        answer, share = plan["answer"], plan["asked"]["bill_uncertainty"]
        rows = [p for p in answer["parameters"] if p["id"] in answer["fit"]]
        used = [r for r in plan["split"] if r["use"] == "fit"]
        b = bench(plan, stop, progress, ("fit",))
        found = cal.fit(rows, used, b, share)
        # The values are final here. Only now are the holdout and its years read.
        held = [r for r in plan["split"] if r["use"] == "holdout"]
        last = bench(plan, stop, lambda n: progress(b.simulations + n), ("holdout",))
        before, after = (b([v], used)[0] + last([v], held)[0] for v in ({}, found["values"]))
        scores = cal.judge([*used, *held], before, after, len(rows))
        columns = found.pop("columns")
        found["parameters"] = cal.with_locked(found, answer)
        return {**found, "prior_sensitivity": cal.prior_sensitivity([columns[r["id"]] for r in rows], [r["id"] for r in rows]), "expectation": cal.with_prior([columns[r["id"]] for r in rows], rows, found["values"]), "scores": scores, "improves_holdout": {f: s["improves_holdout"] for f, s in scores.items()}, "bills": cal.pairs([*used, *held], before, after),
                "warnings": [*cal.warnings_of(found, scores, answer), *plan["warnings"]], "holdout_seen_before": store.seen(plan), "simulations": b.simulations + last.simulations, "from_store": b.reused + last.reused, "statement": cal.STATEMENT}

    # --- jobs ----------------------------------------------------------------------------------
    def work(kind: str, key: str, attempt: str) -> Any:
        def job(_doc: dict, stop: Any, progress: Any) -> dict[str, str]:
            try:
                store.step(key, attempt, "running")
                doc = store.job(key, kind)
                if doc["engine"] != adapter.build():
                    raise ValueError("EnergyPlus is another build than the one of the plan; make a new plan")
                answer = (the_plan if kind == "plan" else the_fit)(doc, stop, lambda n: progress(n, 0))
                if stop.is_set():
                    raise cal.Interrupted("stopped")
                store.step(key, attempt, "done", answer=answer)
                return {f"{kind}_id": key}
            except Stale:
                raise
            except Exception as exc:
                store.step(key, attempt, *(("interrupted",) if stop.is_set() or isinstance(exc, cal.Interrupted) else ("failed", str(exc)[:600])))
                raise
            finally:
                alive.discard(attempt)
        return job

    def start(kind: str, accept: Any) -> dict[str, Any]:
        """accept(attempt) stores the job or opens it again, and gives its document."""
        attempt = str(uuid.uuid4())
        with starting:
            alive.add(attempt)
            try:
                doc = accept(attempt)
            except BaseException as exc:
                alive.discard(attempt)
                if isinstance(exc, Stale):
                    raise fail(409, "conflict", str(exc)) from exc
                raise
            key = doc[f"{kind}_id"]

            def dropped() -> None:
                try:
                    store.step(key, attempt, "interrupted")
                finally:
                    alive.discard(attempt)
            open_ = [p for p in doc.get("parameters", ()) if p["value"] is not None]
            years = len({y for r in doc["split"] if r["use"] == "fit" for y in range(int(r["start"][:4]), int(r["end"][:4]) + 1)}) if kind == "plan" else 1
            total = years * (1 + 2 * len(open_) + (doc["steps_per_hour"] != doc["model_steps_per_hour"])) if kind == "plan" else 6 + 14 * len(doc["fitting"])  # about
            try:
                lab.submit({"id": attempt, "kind": f"calibration {kind}", "title": "", f"{kind}_id": key, "model_sha256": doc["model"]["sha256"], "total": total}, work(kind, key, attempt), dropped)
            except BaseException as exc:
                if attempt not in lab.stops:
                    store.step(key, attempt, "interrupted", f"{exc}; resume starts it")
                    alive.discard(attempt)
                if isinstance(exc, experiments.Full):
                    raise fail(429, "busy", f"{exc}. It is stored as {key}; resume starts it") from exc
                raise
            return shown(kind, key)

    def shown(kind: str, key: str) -> dict[str, Any]:
        doc = store.job(key, kind)
        attempt = doc.pop("attempt")
        doc.pop("cancel")
        if kind == "plan":
            doc.pop("candidate_id")
            made = store.fit_of(key)
            doc["fit_id"] = made and made["fit_id"]
        now = lab.docs.get(attempt) if attempt else None
        doc["progress"] = {"simulations_done": now["done"], "expected": now.get("total"), "stopping": bool(store.job(key, kind)["cancel"])} if now else None
        return doc

    def resume(kind: str, key: str) -> dict[str, Any]:
        with starting:
            doc = find(kind, key)
            if doc["attempt"] in alive:
                raise fail(409, "conflict", f"this {kind} is still {'stopping' if doc['cancel'] else doc['state']}")
            if doc["attempt"]:  # its end could not be stored
                store.step(key, doc["attempt"], "interrupted")
            return start(kind, lambda attempt: store.reopen(key, attempt) or store.job(key, kind))

    def cancel(kind: str, key: str) -> dict[str, Any]:
        with starting:
            doc = find(kind, key)
            if doc["attempt"]:
                store.ask_cancel(key)
                try:
                    lab.cancel(doc["attempt"])
                except KeyError:
                    pass
        return shown(kind, key)

    @app.get("/api/calibration/plans", tags=["calibration"])
    def list_plans():
        return {"plans": [{k: p[k] for k in ("plan_id", "created_at", "state", "error", "bills_id", "bills_sha256", "origin", "model", "observations", "holdout_seen_before")} | {"fit": p["answer"] and p["answer"]["fit"]} for p in store.jobs("plan")]}

    @app.get("/api/calibration/plans/{plan_id}", tags=["calibration"])
    def read_plan(plan_id: uuid.UUID):
        """The use of every bill, and for every parameter whether it may be fitted and why. `answer` is there when the job is done."""
        find("plan", plan_id)
        return shown("plan", str(plan_id))

    @app.delete("/api/calibration/plans/{plan_id}", tags=["calibration"], dependencies=[may_propose])
    def cancel_plan(plan_id: uuid.UUID):
        """Stop the computation. The plan with its holdout stays."""
        return cancel("plan", str(plan_id))

    @app.post("/api/calibration/plans/{plan_id}/resume", tags=["calibration"], status_code=202, dependencies=[may_propose])
    def resume_plan(plan_id: uuid.UUID):
        """Go on after a stop. Simulations that were finished are not repeated."""
        return resume("plan", str(plan_id))

    @app.post("/api/calibration/plans/{plan_id}/fit", tags=["calibration"], status_code=202, dependencies=[may_propose])
    def start_fit(plan_id: uuid.UUID):
        """Fit what the plan allows, on the fit bills only, then score the holdout once. A plan has one fit; asking again gives the same one."""
        schema()
        key = str(plan_id)
        with starting:
            plan = find("plan", key)
            if plan["state"] != "done":
                raise fail(409, "conflict", f"the plan is {plan['state']}")
            if not plan["answer"]["fit"]:
                raise fail(422, "invalid", "the plan allows no parameter: " + "; ".join(f"{p['id']}: {p['reason']}" for p in plan["answer"]["parameters"])[:500])
            if old := store.fit_of(key):
                return shown("fit", old["fit_id"])
            return start("fit", lambda attempt: store.add_job("fit", key, {"plan_id": key, "bills_id": plan["bills_id"], "bills_sha256": plan["bills_sha256"], "model": plan["model"], "engine": plan["engine"], "origin": plan["origin"], "fitting": plan["answer"]["fit"]}, attempt))

    @app.get("/api/calibration/fits", tags=["calibration"])
    def list_fits():
        return {"fits": [{k: f[k] for k in ("fit_id", "created_at", "state", "error", "plan_id", "bills_id", "origin", "model", "candidate_id")} | {k: f["answer"] and f["answer"][k] for k in ("values", "improves_holdout")} for f in store.jobs("fit")]}

    @app.get("/api/calibration/fits/{fit_id}", tags=["calibration"])
    def read_fit(fit_id: uuid.UUID):
        """Values with their uncertainty, the three starts, both scores for each fuel, and warnings."""
        find("fit", fit_id)
        doc = shown("fit", str(fit_id))
        return {**doc, "candidate_open": any(c["id"] == doc["candidate_id"] for c in revisions.candidates()) if doc["candidate_id"] else None}

    @app.delete("/api/calibration/fits/{fit_id}", tags=["calibration"], dependencies=[may_propose])
    def cancel_fit(fit_id: uuid.UUID):
        """Stop. The holdout was not looked at unless the fit had ended."""
        return cancel("fit", str(fit_id))

    @app.post("/api/calibration/fits/{fit_id}/resume", tags=["calibration"], status_code=202, dependencies=[may_propose])
    def resume_fit(fit_id: uuid.UUID):
        """The same fit from its begin. Simulations that were finished are read from the store, so it gives the same answer sooner."""
        return resume("fit", str(fit_id))

    # --- candidate -----------------------------------------------------------------------------
    @app.post("/api/calibration/fits/{fit_id}/candidate", tags=["calibration"], status_code=201, dependencies=[may_propose])
    def fit_candidate(fit_id: uuid.UUID, body: Optional[CandidateBody] = None):
        """Make a candidate with the fitted values. The active model stays; check and publish it as usual."""
        body, sch = body or CandidateBody(), schema()
        with starting:
            done = find("fit", fit_id)
            if done["state"] != "done":
                raise fail(409, "conflict", f"the fit is {done['state']}")
            plan, answer = store.job(done["plan_id"], "plan"), done["answer"]
            provenance = {"fit_id": done["fit_id"], "plan_id": plan["plan_id"], "bills_id": plan["bills_id"], "bills_sha256": plan["bills_sha256"], "origin": plan["origin"], "from_model_sha256": plan["model"]["sha256"], "values": answer["values"], "scores": answer["scores"],
                          "improves_holdout": answer["improves_holdout"], "warnings": answer["warnings"], "statement": cal.STATEMENT}
            if old := next((c for c in revisions.candidates() if c["id"] == done["candidate_id"]), None):
                return {**old, "already_staged": True, "provenance": provenance}
            text = cal.apply(store.file(plan["model"]["sha256"]).decode("utf-8"), sch, answer["values"])
            if text.encode("utf-8") == store.file(plan["model"]["sha256"]):
                raise fail(422, "invalid", "the fitted values are those of the model, so nothing would change")
            shown_scores = ", ".join(f"{f} holdout CV(RMSE) {s['holdout']['before']['cvrmse_pct']} -> {s['holdout']['after']['cvrmse_pct']} %" for f, s in answer["scores"].items())
            note = f"calibration on {plan['origin']} bills; plan {plan['plan_id']}; bills sha256 {plan['bills_sha256']}; {', '.join(f'{k}={v:.5g}' for k, v in answer['values'].items())}; {shown_scores}" + (f"; {re.sub(r'[^ -~]', ' ', body.note)}" if body.note else "")
            weather = plan["model"]["weather_sha256"]
            row = model_workspace.stage(text, note[:700], None if body.on_current else plan["token"], store.file(weather) if weather else None)
            store.set_candidate(done["fit_id"], row["id"])
            return {**row, "provenance": provenance}
