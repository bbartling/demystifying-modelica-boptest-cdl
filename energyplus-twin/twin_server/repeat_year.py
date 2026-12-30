"""Repeat the calibrated year of an imported model, as it was checked: the same text, weather, bills and number of fitted parameters.

A person looks first and starts after that. The preview names every input, where the measured values came from and what it may cost. Its hash
starts one simulation, once. The answer is kept beside the import and never changes. The check that is stored with the import, the score of
the model and the model itself stay as they are; a year that does not repeat them is shown as exactly that.

Three things are kept apart, because they do not prove the same:
    stored score    what the check of the import found at its time
    fresh repeat    what EnergyPlus gives now for the same inputs. It shows that the result can be repeated, not that the model is good
    holdout         bills that a fit never saw. The bills of a check came with the request, and nobody told whether they were fitted
"""
from __future__ import annotations

import calendar
import hashlib
import json
import sqlite3
import threading
import uuid
from typing import Any, Mapping

from fastapi import FastAPI
from pydantic import Field

from . import annual, experiments, idf, imports, model, physics, receipts, study, validate
from .api_calibration import OPEN, Stale, Store
from .body import RequestBody
from .store import utc_now

FORMAT = "twin-calibration-repeat/v1"
SAME_KWH = 0.02  # a month that differs less is the same; the stored values have two decimals
MOST = 500
MEANING = {"stored_score": "The check that is kept with the import. This does not change it.", "fresh_repeat": "The same year simulated again now. It shows whether the stored result can be repeated, not whether the model is good.",
           "fitted_data": "The bills of the check. Nobody told this server whether the model was fitted to them.", "independent_holdout": "None. Bills that a fit did not see are named in a calibration plan before the fit."}


class StartBody(RequestBody):
    preview_sha256: str = Field(pattern=r"^[0-9a-f]{64}$", description="Of the preview that was looked at. One preview starts one simulation")


def _digest(doc: Any) -> str:
    return hashlib.sha256(json.dumps(doc, sort_keys=True).encode()).hexdigest()


def _no(why: str, call: str | None = None) -> dict[str, Any]:
    return {"format": FORMAT, "possible": False, "why": why, "next": call}


def preview(imported: Mapping[str, Any], revisions: Any, adapter: Any, earlier: list[Mapping[str, Any]]) -> tuple[dict[str, Any], dict[str, bytes]]:
    """Everything that decides the result, and the bytes that would be simulated. Nothing runs."""
    key, cal = imported["id"], imported["calibration"]
    if imported["kind"] != "calibrated":
        return _no("this import was brought in as a model that nobody has fitted, so there is no calibration to repeat"), {}
    if imported["readiness"] == "inspect_only":
        return _no("this model can not run here"), {}
    checked = cal.get("verified")
    if not checked or not checked.get("measured_kwh"):
        return _no("no measured values are stored with this import. Check the calibration with its twelve bills first", f"POST /api/model/imports/{key}/verify-calibration"), {}
    receipt = next((r for r in reversed(cal.get("receipts", ())) if (r["checked_at"], r["case_sha256"]) == (checked["checked_at"], checked["case_sha256"])), None)
    if receipt is None or not receipts.intact(receipt) or receipt["bills"]["sha256"] != receipts._digest(checked["measured_kwh"]):
        return _no("the receipt of the check is missing or does not belong to the stored bills. Check the calibration again", f"POST /api/model/imports/{key}/verify-calibration"), {}
    text = imports.text_of(revisions, imported)
    try:
        weather = revisions.import_file(key, imported["weather_file"] or f"_checked-weather-{receipt['weather']['sha256'][:12]}.epw")
    except KeyError:
        return _no("the weather file of the check is not stored any more"), {}
    if hashlib.sha256(weather).hexdigest() != receipt["weather"]["sha256"] or model.sha256(text) != receipt["model_sha256"]:
        return _no("the model or the weather file is not the one that was checked"), {}
    m, year = idf.Model(text, idf.schema(adapter.root)), study.period_text(text)
    engine, now = receipt["engine"], adapter.build()
    own = [list(i.fields[:7]) for i in m.all("RunPeriod")]
    active = revisions.active()[0]
    done = [e for e in earlier if e["state"] == "done"]
    fixed = {
        "format": FORMAT, "possible": True, "import_id": key,
        "model": {"sha256": receipt["model_sha256"], "file": imported["model_file"], "case_sha256": study.case_key(year, weather, now)},
        "engine": {"now": now, "at_the_check": engine, "same": now == engine},
        "weather": {"file": receipt["weather"]["name"], "sha256": receipt["weather"]["sha256"], "from": "the import" if imported["weather_file"] else "the installation, as it was at the check", "station": annual.weather(weather)["station"], "typical_year": (imported.get("weather") or {}).get("typical_year", True)},
        "calendar": {"start": f"{model.MODEL_YEAR}-01-01", "end": f"{model.MODEL_YEAR}-12-31", "days": 365, "first_day": calendar.day_name[calendar.weekday(model.MODEL_YEAR, 1, 1)], "note": "The weekdays of this year, and holidays and summer time of the weather file, as in the check. The run periods of the model file are not used", "run_periods_in_the_model": own},
        "schedules": {**annual._schedules(m), "sha256": _digest([[i.kind.casefold(), *i.fields] for i in m.items if i.kind.casefold().startswith("schedule")])},
        "steps_per_hour": physics.Reading(m).steps(),
        "target": {"fuel": checked["fuel"], "unit": "kWh", "months": checked["measured_kwh"], "sha256": receipt["bills"]["sha256"], "fitted_parameters": receipt["bills"]["fitted_parameters"], "receipt_id": receipt["id"], "checked_at": receipt["checked_at"],
                   "came_from": "the request that checked this import", "used_for_fitting": "not known"},
        "stored_score": {**{k: checked[k] for k in ("nmbe_pct", "cvrmse_pct", "limits", "pass")}, "checked_at": checked["checked_at"]},
        "repeats_before": len(earlier), "meaning": MEANING,
    }
    seconds = [e["answer"]["runtime_s"] for e in done]
    cost = {"processes": 1, "seconds": round(sum(seconds) / len(seconds), 1) if seconds else None, "basis": f"{len(seconds)} earlier repeats on this server" if seconds else "not measured yet; the check at the import took about as long",
            "note": "It waits behind other simulations and takes one processor. Live runs go on"}
    return {**fixed, "preview_sha256": _digest(fixed), "model_is_active": active["sha256"] == receipt["model_sha256"], "cost": cost, "open": next((e["repeat_id"] for e in earlier if e["state"] in OPEN), None)}, {"model": text.encode("utf-8"), "weather": weather}


def answer(doc: Mapping[str, Any], result: Mapping[str, Any], checked: Mapping[str, Any]) -> dict[str, Any]:
    target = doc["preview"]["target"]
    if target["fuel"] not in result["monthly_kwh"]:
        raise ValueError(f"the model has no {target['fuel']} meter")
    if result["steps"] != 365 * 24 * result["steps_per_hour"]:
        raise RuntimeError(f"EnergyPlus reported {result['steps']} steps and a year has {365 * 24 * result['steps_per_hour']}")
    months = [round(v, 2) for v in result["monthly_kwh"][target["fuel"]]]
    score = study.score(target["months"], result["monthly_kwh"][target["fuel"]], target["fitted_parameters"])
    gap = max(abs(a - b) for a, b in zip(months, checked["modeled_kwh"]))
    limits = imports.LIMITS
    out = {"score": {**score, "limits": limits, "pass": abs(score["nmbe_pct"]) <= limits["nmbe_pct"] and score["cvrmse_pct"] <= limits["cvrmse_pct"]}, "modeled_kwh": months, "measured_kwh": target["months"], "stored_modeled_kwh": checked["modeled_kwh"],
           "largest_month_difference_kwh": round(gap, 2), "repeats_the_stored_year": gap <= SAME_KWH, "steps_per_hour": result["steps_per_hour"], "runtime_s": result["runtime_s"], "memory_mb": result["memory_mb"],
           "log": {k: v for k, v in (result["log"] or {}).items() if k != "messages"}, "messages": (result["log"] or {}).get("messages", [])[:10], "computed_at": utc_now()}
    return {**out, "sha256": _digest(out)}


def add_routes(app: FastAPI, adapter: Any, revisions: Any, repo: Any, lab: experiments.Lab, fail: Any, may_propose: Any) -> None:
    store, starting, alive = Store(repo), threading.RLock(), set()
    with repo._transaction():  # also when two servers or two clicks try it at once
        repo.db.execute("CREATE UNIQUE INDEX IF NOT EXISTS one_repeat_for_a_preview ON calibration_jobs (json_extract(doc, '$.preview.preview_sha256')) WHERE kind = 'repeat'")
        repo.db.execute("CREATE UNIQUE INDEX IF NOT EXISTS one_repeat_at_a_time ON calibration_jobs (parent) WHERE kind = 'repeat' AND state IN ('queued', 'running')")

    def of(import_id: Any) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        if not hasattr(adapter, "prepare"):
            raise fail(501, "not supported", "this engine does not read EnergyPlus models")
        try:
            doc = revisions.imported(str(import_id))
        except KeyError as exc:
            raise fail(404, "not found", "no such import") from exc
        return doc, [r for r in store.jobs("repeat") if r["import_id"] == str(import_id)]

    def look(import_id: Any) -> tuple[dict[str, Any], dict[str, bytes], dict[str, Any]]:
        doc, earlier = of(import_id)
        try:
            return *preview(doc, revisions, adapter, earlier), doc
        except (ValueError, OSError) as exc:
            raise fail(422, "invalid", str(exc)) from exc

    def shown(row: dict[str, Any]) -> dict[str, Any]:
        now = lab.docs.get(row["attempt"]) if row["attempt"] else None
        return {**{k: v for k, v in row.items() if k not in ("attempt", "cancel", "candidate_id")}, "progress": {"days_done": now["done"], "of": 365, "stopping": row["cancel"]} if now else None}

    def find(key: Any) -> dict[str, Any]:
        try:
            return store.job(str(key), "repeat")
        except KeyError as exc:
            raise fail(404, "not found", "no such repeat") from exc

    @app.get("/api/calibration/imports/{import_id}/repeat", tags=["calibration"])
    def preview_repeat(import_id: uuid.UUID):
        """What a repetition of the calibrated year would use and cost: revision, engine, weather, calendar, schedules, time step, and where the measured values came from. Nothing runs."""
        return look(import_id)[0]

    @app.post("/api/calibration/imports/{import_id}/repeat", tags=["calibration"], status_code=202, dependencies=[may_propose])
    def start_repeat(import_id: uuid.UUID, body: StartBody):
        """Simulate the year of the preview with this hash, in the background. The same hash again gives the same repetition. The stored check, the score and the model stay as they are."""
        with starting:
            earlier = of(import_id)[1]
            if same := next((r for r in earlier if r["preview"]["preview_sha256"] == body.preview_sha256), None):
                return {**shown(same), "already_started": True}
            now, files, imported = look(import_id)
            if not now["possible"]:
                raise fail(422, "invalid", now["why"])
            if now["open"]:
                raise fail(409, "conflict", f"the repetition {now['open']} of this import has not ended")
            if now["preview_sha256"] != body.preview_sha256:
                raise fail(409, "conflict", "the inputs changed since this preview. Look at the new one first")
            if len(store.jobs("repeat")) >= MOST:
                raise fail(507, "storage full", f"{MOST} are stored already")
            attempt = str(uuid.uuid4())
            checked = imported["calibration"]["verified"]
            try:
                row = store.add_job("repeat", str(import_id), {"import_id": str(import_id), "preview": now, "modeled_at_the_check": checked["modeled_kwh"]}, attempt, list(files.values()))
            except sqlite3.IntegrityError as exc:  # another server on the same database was faster
                raise fail(409, "conflict", "this preview was started in this moment") from exc
            key = row["repeat_id"]
            alive.add(attempt)
            shas = {n: hashlib.sha256(d).hexdigest() for n, d in files.items()}

            def job(_doc: dict, stop: Any, progress: Any) -> dict[str, str]:
                try:
                    store.step(key, attempt, "running")
                    if adapter.build() != now["engine"]["now"]:
                        raise ValueError("EnergyPlus is another build than in the preview")
                    text = store.file(shas["model"]).decode("utf-8")
                    validate.require_safe(text)
                    result = study.simulate(study.period_text(text), store.file(shas["weather"]), adapter.root, stop=stop, days=lambda n: progress(n, 365))  # never from the cache
                    if adapter.build() != now["engine"]["now"]:
                        raise ValueError("EnergyPlus was changed during the simulation")
                    store.step(key, attempt, "done", answer=answer({"preview": now}, result, {"modeled_kwh": checked["modeled_kwh"]}))
                    return {"repeat_id": key}
                except Stale:
                    raise
                except Exception as exc:
                    store.step(key, attempt, *(("interrupted", "it was stopped before its end; look at a new preview to start again") if stop.is_set() else ("failed", str(exc)[:600])))
                    raise
                finally:
                    alive.discard(attempt)

            def dropped() -> None:
                try:
                    store.step(key, attempt, "interrupted", "it was stopped before it began; look at a new preview to start again")
                finally:
                    alive.discard(attempt)
            try:
                lab.submit({"id": attempt, "kind": "calibration repeat", "title": "", "repeat_id": key, "model_sha256": now["model"]["sha256"], "total": 365}, job, dropped)
            except experiments.Full as exc:
                store.step(key, attempt, "failed", str(exc))
                alive.discard(attempt)
                raise fail(429, "busy", str(exc)) from exc
            return {**shown(find(key)), "already_started": False}

    @app.get("/api/calibration/repeats", tags=["calibration"])
    def list_repeats(import_id: uuid.UUID | None = None):
        """Repetitions of calibrated years, oldest first. None is ever changed or replaced."""
        return {"repeats": [shown(r) for r in store.jobs("repeat") if import_id is None or r["import_id"] == str(import_id)]}

    @app.get("/api/calibration/repeats/{repeat_id}", tags=["calibration"])
    def read_repeat(repeat_id: uuid.UUID):
        """The inputs as they were looked at, the progress, and the answer when it is done."""
        return shown(find(repeat_id))

    @app.delete("/api/calibration/repeats/{repeat_id}", tags=["calibration"], dependencies=[may_propose])
    def cancel_repeat(repeat_id: uuid.UUID):
        """Stop it. What was asked for stays written down; there is no part of a result."""
        row = find(repeat_id)
        if row["attempt"]:
            store.ask_cancel(row["repeat_id"])
            try:
                lab.cancel(row["attempt"])
            except KeyError:
                pass
        return shown(find(repeat_id))
