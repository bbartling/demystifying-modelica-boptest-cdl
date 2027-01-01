"""Routes for physics settings, experiments, uncertainty and identifiability. create_app() in api.py adds them to the application."""
from __future__ import annotations

import hashlib
import json
import uuid
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Literal, Optional, Union

from fastapi import FastAPI, Query
from pydantic import Field, field_validator

from . import annual, advice, checks, clock, engineering, experiments, identifiability, idf, model_workspace, physics, uncertainty, timesteps
from .api_models import VERSION, resolver
from .body import RequestBody
from .snapshot import Snapshot


class Change(RequestBody):
    id: str = Field(max_length=60, description="Setting of GET /api/model/physics")
    value: Union[int, float, str]
    name: Optional[str] = Field(None, max_length=200, description="Name of the object, for settings that belong to one zone, material or similar")


class PhysicsBody(RequestBody):
    changes: list[Change] = Field([], max_length=60)
    profile: Optional[str] = Field(None, max_length=60, description="Start from this profile; changes come after it")
    version: str = Field("active", max_length=80)
    note: str = Field("", max_length=500)
    expected_sha256: Optional[str] = Field(None, pattern="^[0-9a-f]{64}$", description="before_sha256 of the preview. Staging answers 412 when the model is another one by now")


class SensorQuery(RequestBody):
    version: str = Field("active", max_length=80)
    zone: str = Field(min_length=1, max_length=200)
    location: Literal["wall", "pole", "supply duct", "return duct", "surface"]
    point: Optional[str] = Field(None, max_length=200)
    height_m: Optional[float] = Field(None, ge=0, le=100)
    mounting: Optional[str] = Field(None, max_length=60)
    time_constant_s: Optional[float] = Field(None, ge=0)
    delay_s: Optional[float] = Field(None, ge=0)
    radiation: Optional[str] = Field(None, max_length=60)
    node: Optional[str] = Field(None, max_length=200)
    mixing: Optional[str] = Field(None, max_length=60)
    surface: Optional[str] = Field(None, max_length=200)


class Case(RequestBody):
    name: str = Field(min_length=1, max_length=80)
    changes: list[Change] = Field([], max_length=60)
    profile: Optional[str] = Field(None, max_length=60)


class ExperimentBody(RequestBody):
    title: str = Field("", max_length=200)
    version: str = Field("active", max_length=80)
    cases: list[Case] = Field([], max_length=experiments.MAX_CASES, description="The first case is the reference. Empty: a ladder of timesteps from 1 to 15 minutes")
    start: tuple[int, int] = Field((1, 1), description="Month and day")
    days: int = Field(365, ge=1, le=365)


class Period(RequestBody):
    name: str = Field(min_length=1, max_length=40)
    start: tuple[int, int] = Field(description="Month and day")
    days: int = Field(7, ge=1, le=365, description="At most 14, or 365")


class TimestepBody(RequestBody):
    version: str = Field("active", max_length=80)
    steps: list[int] = Field([6, 60], min_length=1, max_length=4, description="Zone steps per hour, beside those of the model")
    periods: list[Period] = Field([], max_length=3, description="Empty: the typical winter and summer week that the weather file names")


class Parameter(RequestBody):
    id: str = Field(min_length=1, max_length=60)
    object: str = Field(max_length=100)
    name: str = Field(max_length=200)
    field: str = Field(max_length=120, description="Field name of Energy+.schema.epJSON")
    low: float
    high: float
    prior_sd: Optional[float] = Field(None, gt=0, description="Left out: even distribution between low and high")


class AnnualBody(RequestBody):
    version: str = Field("active", max_length=80)
    controllers: list[Literal["native", "cdl_thermostat"]] = Field(["native"], min_length=1, max_length=2, description="native: the schedules and thermostats of the model. cdl_thermostat: the shared CDL thermostat once a minute, with the same setpoint schedules")
    steps_per_hour: Optional[int] = Field(None, description="Steps of the native run in an hour, 1 to 60. 1 is an hourly simulation, the fastest. Empty: those of the model, as a calibration uses them")

    @field_validator("steps_per_hour")
    @classmethod
    def divides_an_hour(cls, v: Optional[int]) -> Optional[int]:
        if v is not None and (v < 1 or v > 60 or 60 % v):
            raise ValueError("must be 1, 2, 3, 4, 5, 6, 10, 12, 15, 20, 30 or 60")
        return v


class IdentifyBody(RequestBody):
    version: str = Field("active", max_length=80)
    parameters: list[Parameter] = Field(min_length=1, max_length=identifiability.MAX_PARAMETERS)
    tier: Literal[0, 1, 2] = Field(0, description="0: monthly energy. 1: hourly electricity. 2: also zone temperatures")
    energy_uncertainty: float = Field(0.05, gt=0, le=1, description="Of one energy value, as a part of the mean; model error included")
    temperature_uncertainty_k: float = Field(0.5, gt=0, le=10)


class Reading(RequestBody):
    ts: str = Field(max_length=40, description="When it was measured. With a UTC offset, or as the clock of the building together with tz")
    value: Optional[float] = None
    arrival: Optional[str] = Field(None, max_length=40, description="When it was received, with a UTC offset. Left out: at ts")
    quality: Literal["good", "uncertain", "bad"] = Field("good", description="Only good readings are evidence")
    fold: Optional[Literal[0, 1]] = Field(None, description="Only for the hour that a building's clock shows twice: 0 first, 1 second")


class ResidualBody(RequestBody):
    measured: Union[list[Reading], list[Optional[float]]] = Field(min_length=1, max_length=100_000, description="Readings with times. Or, with contiguous, one number or null for every interval")
    simulated: Union[list[Reading], list[Optional[float]]] = Field(min_length=1, max_length=100_000, description="In the same form. A simulated value belongs to the end of its interval")
    start: Optional[str] = Field(None, max_length=40, description="Begin of the first interval, with a UTC offset. Needed for readings with times")
    count: Optional[int] = Field(None, ge=3, le=100_000, description="Number of intervals. Needed for readings with times")
    known_at: Optional[str] = Field(None, max_length=40, description="Decide with what had arrived by then. Left out: with everything, afterwards")
    tz: Optional[str] = Field(None, max_length=60, description="IANA name of the building's clock, for times without an offset")
    max_age_s: float = Field(0, ge=0, description="An older reading may be shown for an empty interval. It never counts as evidence")
    contiguous: bool = Field(False, description="Needed for lists of numbers: you state that no interval was left out, and that null marks every gap")
    step_seconds: float = Field(60, gt=0)
    budget: dict[str, Any] = Field(description="Sources of GET /api/uncertainty, each a number or {value, given_as}")
    sensor: Optional[dict[str, float]] = Field(None, description="time_constant_s, delay_s, offset, resolution")
    clock_uncertainty_s: float = Field(0, ge=0, description="Largest plausible clock error, plus or minus. It counts as evenly spread, so it is divided by the root of 3")
    hold_s: float = Field(900, ge=0, description="A difference counts only when it lasts this long without a gap")


def compare_series(body: ResidualBody) -> dict[str, Any]:
    timed = [bool(rows) and isinstance(rows[0], Reading) for rows in (body.measured, body.simulated)]
    more = {"budget": body.budget, "sensor": body.sensor, "clock_s": body.clock_uncertainty_s, "hold_s": body.hold_s}
    if not any(timed):
        if not body.contiguous:
            raise ValueError("lists of numbers have no times, so a gap can not be seen. Send readings {ts, value} with start and count, or set contiguous to true and put null into every interval without a value")
        if body.known_at or body.start:
            raise ValueError("start and known_at need readings with times")
        return uncertainty.residuals(body.measured, body.simulated, body.step_seconds, **more)
    if not all(timed) or body.start is None or body.count is None:
        raise ValueError("readings with times need them in both series, and start and count")
    if body.step_seconds != int(body.step_seconds):
        raise ValueError("readings with times need a step of whole seconds")

    def rows(series: list[Any]) -> list[dict[str, Any]]:
        out = []
        for r in series:
            ts = clock.from_site_time(r.ts, body.tz, r.fold).isoformat() if body.tz else r.ts
            out.append({"ts": ts, "value": r.value, "quality": r.quality, "arrival": r.arrival})
        return out
    return uncertainty.residuals_at(rows(body.measured), rows(body.simulated), clock.parse_utc(body.start), int(body.step_seconds), body.count, known_at=clock.parse_utc(body.known_at) if body.known_at else None,
                                    max_age_s=body.max_age_s, **more)


@lru_cache(maxsize=4)
def described(text: str, engine_version: str, decision: str) -> str:
    """physics.describe, kept because a large building takes seconds. Text, engine and score are all that it reads."""
    return json.dumps(physics.describe(text, engine_version, decision=json.loads(decision)))


def add_routes(app: FastAPI, adapter: Any, revisions: Any, fail: Any, may_propose: Any, years: Path | None = None) -> experiments.Lab:
    lab = experiments.Lab(adapter, years)
    able = hasattr(adapter, "prepare")

    pick = resolver(fail)

    def changed(body: PhysicsBody, snap: Snapshot) -> dict[str, Any]:
        try:
            seen = physics.preview(snap.text, [c.model_dump() for c in body.changes], body.profile)
            decision = model_workspace.score_of(snap, adapter)
            return {**seen, "ends_calibration": seen["changed"] and decision["applies"] is True, "score_before": decision}
        except ValueError as exc:
            raise fail(422, "invalid", str(exc)) from exc

    @app.get("/api/model/physics", tags=["physics"])
    def model_physics(version: str = Query("active", description=VERSION)):
        """Every physics setting with its declared and effective value, what does not fit together, and answers to common questions."""
        try:
            snap = pick(version)
            return json.loads(described(snap.text, adapter.engine_version, json.dumps(model_workspace.score_of(snap, adapter))))
        except ValueError as exc:
            raise fail(422, "invalid", str(exc)) from exc

    @app.get("/api/physics/catalog", tags=["physics"])
    def physics_catalog():
        """The knowledge behind it, without a model: settings, room air models, weather inputs, clocks and profiles."""
        return physics.catalog()

    @app.get("/api/model/physics/answers", tags=["physics"])
    def physics_answers(version: str = Query("active", max_length=80, description=VERSION), zone: Optional[str] = Query(None, max_length=200, description="Only this zone")):
        """Answers per zone, surface, layer and sensor position, with the lines that prove them, and experiments that this model can run. `basis` is engine after a check of this model."""
        snap = pick(version)
        report = checks.lookup(snap, adapter, revisions) if snap.weather_known else None
        try:
            doc = advice.answers(snap.text, engine=(report or {}).get("physics"), zone=zone)
        except KeyError as exc:
            raise fail(404, "not found", str(exc).strip("'\"")) from exc
        except ValueError as exc:
            raise fail(422, "invalid", str(exc)) from exc
        return {**snap.identity(), "engine": adapter.build() if able else None, "report_at": report["created_at"] if report and report.get("physics") else None, **doc}

    @app.get("/api/model/engineering-report", tags=["physics"])
    def engineering_report(version: str = Query("active", max_length=80, description=VERSION), experiment_id: Optional[uuid.UUID] = Query(None, description="A finished comparison of time steps of this model")):
        """Every step in one form: objects, reason, evidence, confidence, assumptions, units, references, change, prerequisites, way back and proof. It says when to leave things alone, and changes nothing."""
        snap = pick(version)
        study = None
        if experiment_id:
            study = lab.docs.get(str(experiment_id))
            if study is None:
                raise fail(404, "not found", "no such experiment")
            if study["kind"] != "timesteps" or study["state"] != "done" or study["model_sha256"] != snap.sha256:
                raise fail(422, "invalid", "this is no finished comparison of time steps of this model")
        stored = checks.lookup(snap, adapter, revisions) if snap.weather_known else None
        try:
            doc = engineering.report(snap.text, idf.schema(adapter.root) if able else None, (stored or {}).get("physics"), study)
        except ValueError as exc:
            raise fail(422, "invalid", str(exc)) from exc
        return {**snap.identity(), "engine": adapter.build(), "report_at": stored["created_at"] if stored and stored.get("physics") else None, **doc}

    @app.get("/api/model/physics/sensor", tags=["physics"])
    def physics_sensor(body: Annotated[SensorQuery, Query()]):
        """Which simulated value stands for a sensor, and what has to be known first. Stores nothing."""
        snap = pick(body.version)
        report = checks.lookup(snap, adapter, revisions) if snap.weather_known else None
        try:
            return {**snap.identity(), **advice.sensor(snap.text, body.zone, body.location, body.model_dump(exclude={"version", "zone", "location"}), engine=(report or {}).get("physics"))}
        except KeyError as exc:
            raise fail(404, "not found", str(exc).strip("'\"")) from exc
        except ValueError as exc:
            raise fail(422, "invalid", str(exc)) from exc

    @app.post("/api/model/physics/preview", tags=["physics"], dependencies=[may_propose])
    def physics_preview(body: PhysicsBody):
        """The text difference and new findings of a change. Stores nothing."""
        return {k: v for k, v in changed(body, pick(body.version)).items() if k != "idf"}

    @app.post("/api/model/physics/stage", tags=["physics"], status_code=201, dependencies=[may_propose])
    def physics_stage(body: PhysicsBody):
        """Store the change as a candidate. The active model stays; check and publish the candidate as usual."""
        snap = pick(body.version)
        seen = changed(body, snap)
        if body.expected_sha256 and body.expected_sha256 != seen["before_sha256"]:
            raise fail(412, "stale version", "the model is another one than in the preview; preview the change again")
        if not seen["changed"]:
            raise fail(422, "invalid", "nothing would change")
        if seen["blocked"]:
            raise fail(422, "invalid", next(f["message"] for f in seen["findings"] if f["severity"] == "error"))
        words = ", ".join(f"{c['id']}={c['to']}" for c in seen["changes"])
        candidate = model_workspace.stage(seen["idf"], (body.note or f"physics: {words}")[:500], snap.token, snap.weather)
        return {**candidate, **{k: seen[k] for k in ("changes", "findings", "ends_calibration")}}

    # --- background work -----------------------------------------------------------------------
    def submit(work: Any) -> dict[str, Any]:
        if not able:
            raise fail(501, "not supported", "this engine does not read EnergyPlus models")
        try:
            return work()
        except experiments.Full as exc:
            raise fail(409, "conflict", str(exc)) from exc
        except (ValueError, OSError) as exc:
            raise fail(422, "invalid", str(exc)) from exc

    @app.post("/api/experiments", tags=["physics"], status_code=202, dependencies=[may_propose])
    def start_experiment(body: ExperimentBody):
        """Simulate variants of a model over the same period in the background. The active model and live runs are not touched."""
        snap = pick(body.version)
        return submit(lambda: lab.start(snap.text, snap.weather_bytes(adapter), body.model_dump(), snap.identity()))

    @app.post("/api/experiments/timesteps", tags=["physics"], status_code=202, dependencies=[may_propose])
    def start_timesteps(body: TimestepBody):
        """Compare the time step of a model with others, once with the same equipment and once sized again. Read it at GET /api/experiments/{id}. The model, its calibration and live runs are not touched."""
        snap = pick(body.version)

        def work():
            data = snap.weather_bytes(adapter)
            planned = timesteps.plan(snap.text, data, body.model_dump(), idf.schema(adapter.root))
            doc = {"kind": "timesteps", "title": "Time steps", "model_sha256": snap.sha256, "weather_sha256": hashlib.sha256(data).hexdigest(), "source": snap.identity(), "plan": planned, "total": planned["total"]}
            return lab.submit(doc, lambda _doc, stop, progress: timesteps.run(snap.text, data, adapter, planned, lab.workers, stop, progress))
        return submit(work)

    @app.post("/api/annual", tags=["physics"], status_code=202, dependencies=[may_propose])
    def start_annual(body: AnnualBody):
        """Simulate one year now, in the background. done counts its days. This is no score and no fit. The newest results outlive a restart. Read it at GET /api/experiments/{id}. The active model and live runs are not touched."""
        snap = pick(body.version)

        def work():
            data = snap.weather_bytes(adapter)
            cases = annual.plan(snap.text, body.controllers, body.steps_per_hour, idf.schema(adapter.root))
            decision = model_workspace.score_of(snap, adapter)
            labels = {"weather": annual.weather(data), "physics": annual.methods(idf.Model(snap.text))}
            doc = {"kind": "annual", "title": "A fresh year", "model_sha256": snap.sha256, "weather_sha256": labels["weather"]["sha256"], "source": snap.identity(), "total": 365 * len(cases), "steps_per_hour": cases[0]["steps_per_hour"]}
            return lab.submit(doc, lambda _doc, stop, progress: annual.run(cases, snap, data, adapter, decision, labels, stop, progress))
        return submit(work)

    @app.post("/api/calibration/identifiability", tags=["physics"], status_code=202, dependencies=[may_propose])
    def start_identifiability(body: IdentifyBody):
        """Move every parameter up and down for a simulated year and say which ones the measurements could determine."""
        snap, rows = pick(body.version), [p.model_dump() for p in body.parameters]
        text = snap.text

        def work():
            data = snap.weather_bytes(adapter)
            schema = idf.schema(adapter.root)
            if schema is None:
                raise ValueError("this EnergyPlus has no Energy+.schema.epJSON, which names the fields")
            identifiability.plan(text, schema, rows)  # refuse at once
            doc = {"kind": "identifiability", "title": "", "model_sha256": snap.sha256, "weather_sha256": hashlib.sha256(data).hexdigest(), "source": snap.identity(), "total": 1 + 2 * len(rows)}
            return lab.submit(doc, lambda _doc, stop, progress: identifiability.run(text, data, adapter, rows, body.tier, body.energy_uncertainty, body.temperature_uncertainty_k, lab.workers, stop, progress))
        return submit(work)

    @app.get("/api/experiments", tags=["physics"])
    def list_experiments():
        """Kept until the server ends, the newest twenty."""
        return {"experiments": lab.list()}

    @app.get("/api/experiments/{experiment_id}", tags=["physics"])
    def read_experiment(experiment_id: uuid.UUID):
        try:
            return lab.get(str(experiment_id))
        except KeyError as exc:
            raise fail(404, "not found", "no such experiment") from exc

    @app.delete("/api/experiments/{experiment_id}", tags=["physics"], dependencies=[may_propose])
    def cancel_experiment(experiment_id: uuid.UUID):
        try:
            return lab.cancel(str(experiment_id))
        except KeyError as exc:
            raise fail(404, "not found", "no such experiment") from exc

    # --- measurement ---------------------------------------------------------------------------
    @app.get("/api/calibration/tiers", tags=["physics"])
    def calibration_tiers():
        """What each kind of measurement can determine, and what to measure next."""
        return {"tiers": identifiability.TIERS, "per_parameter": identifiability.PER_PARAMETER}

    @app.get("/api/uncertainty", tags=["physics"])
    def uncertainty_framework():
        return uncertainty.framework()

    @app.post("/api/uncertainty/residuals", tags=["physics"], dependencies=[may_propose])
    def uncertainty_residuals(body: ResidualBody):
        """Compare measured with simulated values. Says whether the difference stayed larger than its uncertainty, whether the data suffice, and never which part is broken."""
        try:
            return compare_series(body)
        except (ValueError, TypeError, KeyError) as exc:
            raise fail(422, "invalid", str(exc)) from exc

    return lab
