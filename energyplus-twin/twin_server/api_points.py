"""The routes for the choice of surfaces with points, for ids after an edit and for the plausibility of the HVAC. create_app() in api.py adds them."""
from __future__ import annotations

import uuid
from functools import lru_cache
from typing import Any, Optional

from fastapi import FastAPI, Query

from . import graph, idf, plausibility, profiles, reconcile, selection
from .api_models import VERSION, resolver

MINUTES = 1440  # the newest steps of a run that are looked at


@lru_cache(maxsize=4)
def _design(text: str, root: Any) -> dict[str, Any]:
    return plausibility.design(idf.Model(text, idf.schema(root)))


def add_routes(app: FastAPI, adapter: Any, revisions: Any, repo: Any, fail: Any, may_propose: Any, table_of: Any) -> None:
    pick = resolver(fail)

    def read(version: str) -> idf.Model:
        if not hasattr(adapter, "prepare"):
            raise fail(501, "not supported", "this engine does not read EnergyPlus models")
        return idf.Model(pick(version).text, idf.schema(adapter.root))

    def describe(version: str, choice: selection.Choice) -> dict[str, Any]:
        try:
            m = read(version)
            if not profiles.house_missing(m):
                return {"applies": False, "why": "The bundled house has a fixed list of points, so there is nothing to choose.", "choice": choice.model_dump()}
            return {"applies": True, **selection.resolve(m, choice, [p["name"] for p in graph.build(m, [])["points"]])}
        except (ValueError, OverflowError) as exc:
            raise fail(422, "invalid", str(exc)) from exc

    def running() -> list[dict[str, Any]]:
        """What active runs have. A choice never reaches them."""
        out = []
        for run in repo.runs(active_only=True, limit=100):
            table = table_of(run["run_id"])
            out.append({"run_id": run["run_id"], "surface_points": (table.doc.get("surface_points") if table else None) or {"choice": {"mode": "auto"}}})
        return out

    @app.get("/api/model/points", tags=["models"])
    def model_points(version: str = Query("active", description=VERSION)):
        """The surfaces that get points in the next run, what they cost, and which runs still have an older choice."""
        stored = revisions.surface_choice()
        doc = describe(version, selection.read((stored or {}).get("choice")))
        now = running()
        return {**doc, "decided_at": (stored or {}).get("decided_at"), "active_runs": now, "restart_needed": [r["run_id"] for r in now if doc["applies"] and r["surface_points"].get("id", "auto") != (doc["id"] if stored else "auto")]}

    @app.post("/api/model/points/preview", tags=["models"])
    def model_points_preview(body: selection.Choice, version: str = Query("active", description=VERSION)):
        """What a choice would mean for a model. Nothing is stored."""
        return describe(version, body)

    @app.put("/api/model/points", tags=["models"], dependencies=[may_propose])
    def choose_model_points(body: selection.Choice):
        """Keep a choice for every later run. A run that is active keeps the points that it has, and is not started again."""
        doc = describe("active", body)
        if not doc["applies"] or not doc["fits"]:
            raise fail(422, "invalid", doc["why"])
        revisions.set_surface_choice(body.model_dump())
        return model_points("active")

    @app.get("/api/model/graph/changes", tags=["models"])
    def graph_changes(before: str = Query(description=VERSION), after: str = Query("active", description=VERSION)):
        """Which ids of an earlier model still exist, which are gone, and what a gone one could be now. A person decides; nothing is mapped by itself."""
        try:
            return {"before": pick(before).identity(), "after": pick(after).identity(), **reconcile.compare(graph.build(read(before)), graph.build(read(after)))}
        except ValueError as exc:
            raise fail(422, "invalid", str(exc)) from exc

    @app.get("/api/model/plausibility", tags=["models"])
    def model_plausibility(version: str = Query("active", description=VERSION), run_id: Optional[uuid.UUID] = Query(None, description="Add what this run did. The model is then that of the run")):
        """Questions about the HVAC of a model: what was read and where, what could excuse it, and what to measure next. It changes nothing."""
        m = read(f"run:{run_id}" if run_id else version)
        snap = pick(f"run:{run_id}" if run_id else version)
        try:
            text = _design(snap.text, adapter.root)
            if run_id is None:
                return {**snap.identity(), **text}
            rows = repo.samples(str(run_id))[-MINUTES:]
            seen = plausibility.observed(graph.build(m, []), [r["values"] for r in rows], (repo.run(str(run_id)) or {}).get("step_seconds", 60) / 60)
            return {**snap.identity(), **plausibility.join(text, seen), "run_id": str(run_id), "run_steps": len(rows)}
        except (ValueError, OverflowError) as exc:
            raise fail(422, "invalid", str(exc)) from exc
