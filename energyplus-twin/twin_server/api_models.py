"""Routes for bringing in, checking and describing models. create_app() in api.py adds them to the application."""
from __future__ import annotations

import base64
import uuid
from typing import Any, Literal, Optional

from fastapi import FastAPI, Query
from fastapi.responses import Response
from pydantic import Field

from . import checks, convert, drawing, graph, idf, imports, model, model_workspace, profiles
from .body import RequestBody
from .snapshot import RULES, Snapshot


class FileBody(RequestBody):
    name: str = Field(min_length=1, max_length=120, description="Plain file name")
    text: Optional[str] = None
    base64: Optional[str] = Field(None, description="For a file that is not UTF-8 text")


class ImportBody(RequestBody):
    kind: Literal["calibrated", "fresh"] = Field(description="calibrated: it was fitted to measured data elsewhere. fresh: nobody has compared it with a building")
    model: FileBody = Field(description="IDF or epJSON")
    weather: Optional[FileBody] = Field(None, description="EPW of the building or of the calibration period")
    evidence: list[FileBody] = Field([], description="Bills, meter data, reports. Stored as they are")
    title: str = Field("", max_length=200)
    source: str = Field("", max_length=500, description="Where the model comes from")
    note: str = Field("", max_length=2000)
    calibration: Optional[dict[str, Any]] = Field(None, description="What the supplier claims, for example nmbe_pct, cvrmse_pct, period and method. Stored as a claim only")


class CheckBody(RequestBody):
    idf: str = Field(min_length=1)
    simulate: bool = Field(True, description="Also run one winter and one summer hour. This takes some seconds")


class BillsBody(RequestBody):
    monthly_kwh: list[float] = Field(min_length=12, max_length=12, description="Measured energy, January to December")
    fuel: Literal["electricity", "gas"] = "electricity"
    parameters: int = Field(1, ge=0, le=11, description="p in the Guideline 14 formulas")


def refusal(fail: Any, exc: Exception):
    """422 with the full report when a check has said no."""
    answer = fail(422, "invalid", str(exc).strip("'\""))
    if isinstance(exc, checks.NotVerified):
        answer.detail = {"error": "not verified", "detail": str(exc), "report": exc.report}
    return answer


def resolver(fail: Any) -> Any:
    """The one way of the routes to a model: text and weather file from one transaction, or 404."""
    def pick(version: str) -> Snapshot:
        try:
            return model_workspace.resolve(version)
        except KeyError as exc:
            raise fail(404, "not found", str(exc).strip("'\"")) from exc
    return pick


VERSION = "active, baseline, a version id, revision:<n>, candidate:<id> or run:<id>"


def add_routes(app: FastAPI, adapter: Any, revisions: Any, fail: Any, may_run: Any, may_propose: Any) -> None:
    able = hasattr(adapter, "prepare")

    pick = resolver(fail)

    # --- description ---------------------------------------------------------------------------
    @app.get("/api/model/graph", tags=["models"])
    def model_graph(version: str = Query("active", description=VERSION)):
        """Zones, equipment, air and water connections and points of a model, found in its text. The ids stay the same when names do."""
        text = pick(version).text
        if not able:
            raise fail(501, "not supported", "this engine does not read EnergyPlus models")
        try:
            table = profiles.for_model(text, adapter.root)
            return {**graph.build(idf.Model(text, idf.schema(adapter.root))), "model_sha256": model.sha256(text), "run_profile": table["profile"]}
        except ValueError as exc:
            raise fail(422, "invalid", str(exc)) from exc

    # --- checks --------------------------------------------------------------------------------
    @app.post("/api/model/check", tags=["models"], dependencies=[may_propose])
    def model_check(body: CheckBody):
        """Check a text that is not stored anywhere. Every finding has a line and a recommendation. Nothing becomes active."""
        return checks.verify(body.idf, adapter, None, body.simulate)

    @app.get("/api/model/report", tags=["models"])
    def model_report(version: str = Query("active", description=VERSION)):
        """The stored check of a model with its weather and this EnergyPlus. 404 when it was never checked."""
        snap = pick(version)
        report = checks.lookup(snap, adapter, revisions)
        if report is None:
            raise fail(404, "not found", "no check is stored for this model, weather file and EnergyPlus version")
        return report

    @app.post("/api/model/candidates/{candidate_id}/check", tags=["models"], dependencies=[may_propose])
    def candidate_check(candidate_id: uuid.UUID):
        """Check and simulate a candidate with its own weather file. The report is stored, so publishing does not repeat it."""
        return checks.run_and_store(pick(f"candidate:{candidate_id}"), adapter, revisions)

    # --- imports -------------------------------------------------------------------------------
    def find(import_id: uuid.UUID) -> dict:
        try:
            return revisions.imported(str(import_id))
        except KeyError as exc:
            raise fail(404, "not found", "no such import") from exc

    @app.get("/api/model/imports", tags=["models"])
    def list_imports():
        return {"imports": [{k: v for k, v in doc.items() if k != "findings"} for doc in revisions.imports()]}

    @app.post("/api/model/imports", tags=["models"], status_code=201, dependencies=[may_propose])
    def add_import(body: ImportBody):
        """Keep the original files and say what they are. The active model does not change. Claims about calibration stay claims."""
        try:
            return imports.add(revisions, adapter, body.model_dump())
        except ValueError as exc:
            raise fail(422, "invalid", str(exc)) from exc

    @app.get("/api/model/imports/{import_id}", tags=["models"])
    def read_import(import_id: uuid.UUID):
        return find(import_id)

    @app.get("/api/model/imports/{import_id}/files/{name}", tags=["models"])
    def import_file(import_id: uuid.UUID, name: str):
        """The original bytes."""
        find(import_id)
        try:
            data = revisions.import_file(str(import_id), name)
        except KeyError as exc:
            raise fail(404, "not found", "no such file") from exc
        return Response(data, media_type="application/octet-stream", headers={"Content-Disposition": "attachment", "X-Content-Type-Options": "nosniff"})

    jobs = convert.Jobs()
    app.state.conversions = jobs

    @app.get("/api/model/imports/{import_id}/conversion", tags=["models"])
    def conversion(import_id: uuid.UUID):
        """The steps from the version of the import to the version of this service, what is missing here, the job that runs, and the last result with its differences."""
        job = jobs.of(str(import_id))  # before the record: a job that is done has stored its result already
        doc = find(import_id)
        try:
            way = imports.conversion_plan(revisions, adapter, doc)
        except ValueError as exc:
            raise fail(422, "invalid", str(exc)) from exc
        return {"plan": way, "job": job, "result": doc.get("conversion")}

    @app.post("/api/model/imports/{import_id}/conversion", tags=["models"], status_code=202, dependencies=[may_propose])
    def start_conversion(import_id: uuid.UUID):
        """Convert the text with the programs of the installed EnergyPlus, in the background. The original and the active model stay as they are."""
        doc = find(import_id)
        try:
            way = imports.conversion_plan(revisions, adapter, doc)
        except ValueError as exc:
            raise fail(422, "invalid", str(exc)) from exc
        if not way["possible"]:
            raise fail(422, "invalid", way["why"])
        if (doc.get("conversion") or {}).get("file"):
            raise fail(409, "conflict", "this import has a converted text already")
        try:
            return jobs.start(str(import_id), lambda stop, tell: imports.convert_import(revisions, adapter, str(import_id), stop, tell))
        except convert.Busy as exc:
            raise fail(409, "busy", str(exc)) from exc

    @app.delete("/api/model/imports/{import_id}/conversion", tags=["models"], dependencies=[may_propose])
    def stop_conversion(import_id: uuid.UUID):
        """Stop the conversion that runs. Nothing of it is kept."""
        find(import_id)
        jobs.stop(str(import_id))
        return {"job": jobs.of(str(import_id))}

    @app.post("/api/model/imports/{import_id}/candidate", tags=["models"], status_code=201, dependencies=[may_propose])
    def import_candidate(import_id: uuid.UUID):
        find(import_id)
        try:
            return imports.stage(revisions, str(import_id))
        except ValueError as exc:
            raise fail(422, "invalid", str(exc)) from exc

    @app.post("/api/model/imports/{import_id}/verify-calibration", tags=["models"], dependencies=[may_propose])
    def import_verify(import_id: uuid.UUID, body: BillsBody):
        """Simulate the year of this model here and compare it with the bills. Takes seconds to minutes."""
        find(import_id)
        if not able:
            raise fail(501, "not supported", "this engine does not read EnergyPlus models")
        try:
            return imports.verify_calibration(revisions, adapter, str(import_id), body.monthly_kwh, body.fuel, body.parameters, app.state.closing)
        except ValueError as exc:
            raise fail(422, "invalid", str(exc)) from exc

    @app.delete("/api/model/imports/{import_id}", tags=["models"], dependencies=[may_propose])
    def delete_import(import_id: uuid.UUID):
        """Remove the import and its original files. A candidate or version made of it stays."""
        find(import_id)
        revisions.delete_import(str(import_id))
        return {"deleted": str(import_id)}

    # --- portable copy -------------------------------------------------------------------------
    @app.get("/api/model/export", tags=["models"])
    def model_export(version: str = Query("active", description=VERSION)):
        """Model, weather file and report of one version in one document. `source` says which publication it was. Import its files on another server."""
        return export(pick(version), adapter, revisions)

    @app.get("/api/model/identity", tags=["models"])
    def model_identity(version: str = Query("active", description=VERSION)):
        """Which building this is: text, weather file, score, zones, and whether the drawings of the viewer show it. Ask with run:<id> for the building of a run."""
        snap = pick(version)
        return {**snap.identity(), "token": snap.token, "drawing": drawing.of(snap.text), "score": model_workspace.score_of(snap, adapter)}

    @app.get("/api/model/score", tags=["models"])
    def model_score(version: str = Query("active", description=VERSION)):
        """Whether a calibration score applies to this model with its weather file and this EnergyPlus, and which input decides."""
        snap = pick(version)
        return {**snap.identity(), "score": model_workspace.score_of(snap, adapter)}


def export(snap: Snapshot, adapter: Any, store: Any) -> dict[str, Any]:
    decision = model_workspace.score_of(snap, adapter)
    doc = {"format": "twin-model-export/v1", "version_id": snap.version_id, "sha256": snap.sha256, "source": snap.identity(), "matches_calibrated": decision["applies"] is True, "score": decision,
           "model": {"name": f"{snap.version_id}.idf", "text": snap.text}, "weather": None, "report": checks.lookup(snap, adapter, store) if snap.weather_known else None}
    if snap.weather is not None:
        doc["weather"] = {"name": "weather.epw", "sha256": snap.weather_sha256, "base64": base64.b64encode(snap.weather).decode("ascii")}
    elif not snap.weather_known:
        doc["weather_note"] = RULES[snap.weather_rule]
    elif hasattr(adapter, "prepare"):
        doc["weather_note"] = f"uses {model.calibration()['model']['weather_file']} of the EnergyPlus installation"
    return doc
