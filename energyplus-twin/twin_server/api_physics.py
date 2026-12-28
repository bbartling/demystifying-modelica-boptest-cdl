"""Routes for physics settings, experiments, uncertainty and identifiability. create_app() in api.py adds them to the application."""
from __future__ import annotations

import uuid
from typing import Any, Literal, Optional, Union

from fastapi import FastAPI, Query
from pydantic import Field

from . import experiments, identifiability, idf, model, model_workspace, physics, uncertainty
from .body import RequestBody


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


class Parameter(RequestBody):
    id: str = Field(min_length=1, max_length=60)
    object: str = Field(max_length=100)
    name: str = Field(max_length=200)
    field: str = Field(max_length=120, description="Field name of Energy+.schema.epJSON")
    low: float
    high: float
    prior_sd: Optional[float] = Field(None, gt=0, description="Left out: even distribution between low and high")


class IdentifyBody(RequestBody):
    version: str = Field("active", max_length=80)
    parameters: list[Parameter] = Field(min_length=1, max_length=identifiability.MAX_PARAMETERS)
    tier: Literal[0, 1, 2] = Field(0, description="0: monthly energy. 1: hourly electricity. 2: also zone temperatures")
    energy_uncertainty: float = Field(0.05, gt=0, le=1, description="Of one energy value, as a part of the mean; model error included")
    temperature_uncertainty_k: float = Field(0.5, gt=0, le=10)


class ResidualBody(RequestBody):
    measured: list[float] = Field(min_length=3, max_length=100_000)
    simulated: list[float] = Field(min_length=3, max_length=100_000)
    step_seconds: float = Field(60, gt=0)
    budget: dict[str, Any] = Field(description="Sources of GET /api/uncertainty, each a number or {value, given_as}")
    sensor: Optional[dict[str, float]] = Field(None, description="time_constant_s, delay_s, offset, resolution")
    clock_uncertainty_s: float = Field(0, ge=0, description="Largest plausible clock error, plus or minus. It counts as evenly spread, so it is divided by the root of 3")
    hold_s: float = Field(900, ge=0, description="A difference counts only when it lasts this long")


def add_routes(app: FastAPI, adapter: Any, revisions: Any, fail: Any, may_propose: Any) -> experiments.Lab:
    lab = experiments.Lab(adapter)
    able = hasattr(adapter, "prepare")

    def pick(version: str) -> str:
        try:
            return revisions.candidate_text(version.removeprefix("candidate:")) if version.startswith("candidate:") else model_workspace.version_text(version)
        except KeyError as exc:
            raise fail(404, "not found", str(exc).strip("'\"")) from exc

    def weather_sha(version: str) -> str | None:
        try:
            return model_workspace.weather_of(version)
        except KeyError as exc:
            raise fail(404, "not found", str(exc).strip("'\"")) from exc

    def weather(version: str) -> bytes:
        if version.startswith("candidate:"):
            sha = revisions.candidate_weather(version.removeprefix("candidate:"))
        else:
            sha = weather_sha(version)
        return revisions.blob(sha) if sha else adapter.weather()

    def changed(body: PhysicsBody) -> dict[str, Any]:
        try:
            return physics.preview(pick(body.version), [c.model_dump() for c in body.changes], body.profile)
        except ValueError as exc:
            raise fail(422, "invalid", str(exc)) from exc

    @app.get("/api/model/physics", tags=["physics"])
    def model_physics(version: str = Query("active", description="active, baseline, a version id or candidate:<id>")):
        """Every physics setting with its declared and effective value, what does not fit together, and answers to common questions."""
        try:
            return physics.describe(pick(version), adapter.engine_version)
        except ValueError as exc:
            raise fail(422, "invalid", str(exc)) from exc

    @app.get("/api/physics/catalog", tags=["physics"])
    def physics_catalog():
        """The knowledge behind it, without a model: settings, room air models, weather inputs, clocks and profiles."""
        return physics.catalog()

    @app.post("/api/model/physics/preview", tags=["physics"], dependencies=[may_propose])
    def physics_preview(body: PhysicsBody):
        """The text difference and new findings of a change. Stores nothing."""
        return {k: v for k, v in changed(body).items() if k != "idf"}

    @app.post("/api/model/physics/stage", tags=["physics"], status_code=201, dependencies=[may_propose])
    def physics_stage(body: PhysicsBody):
        """Store the change as a candidate. The active model stays; check and publish the candidate as usual."""
        token = model_workspace.active_revision()["token"]  # read first: text and weather belong to this revision
        seen = changed(body)
        if body.expected_sha256 and body.expected_sha256 != seen["before_sha256"]:
            raise fail(412, "stale version", "the model is another one than in the preview; preview the change again")
        if not seen["changed"]:
            raise fail(422, "invalid", "nothing would change")
        if seen["blocked"]:
            raise fail(422, "invalid", next(f["message"] for f in seen["findings"] if f["severity"] == "error"))
        words = ", ".join(f"{c['id']}={c['to']}" for c in seen["changes"])
        candidate = model_workspace.stage(seen["idf"], (body.note or f"physics: {words}")[:500], token, weather(body.version) if own_weather(body.version) else None)
        return {**candidate, **{k: seen[k] for k in ("changes", "findings", "ends_calibration")}}

    def own_weather(version: str) -> bool:
        if version.startswith("candidate:"):
            return bool(revisions.candidate_weather(version.removeprefix("candidate:")))
        return bool(weather_sha(version))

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
        text = pick(body.version)
        return submit(lambda: lab.start(text, weather(body.version), body.model_dump()))

    @app.post("/api/calibration/identifiability", tags=["physics"], status_code=202, dependencies=[may_propose])
    def start_identifiability(body: IdentifyBody):
        """Move every parameter up and down for a simulated year and say which ones the measurements could determine."""
        text, rows = pick(body.version), [p.model_dump() for p in body.parameters]

        def work():
            data = weather(body.version)
            schema = idf.schema(adapter.root)
            if schema is None:
                raise ValueError("this EnergyPlus has no Energy+.schema.epJSON, which names the fields")
            identifiability.plan(text, schema, rows)  # refuse at once
            doc = {"kind": "identifiability", "title": "", "model_sha256": model.sha256(text), "total": 1 + 2 * len(rows)}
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
        """Compare a measured with a simulated series. Says whether the difference is larger than its uncertainty, never which part is broken."""
        try:
            return uncertainty.residuals(body.measured, body.simulated, body.step_seconds, body.budget, body.sensor, body.clock_uncertainty_s, body.hold_s)
        except (ValueError, TypeError, KeyError) as exc:
            raise fail(422, "invalid", str(exc)) from exc

    return lab
