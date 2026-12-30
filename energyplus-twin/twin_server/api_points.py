"""The routes for the choice of surfaces with points, for ids after an edit, for the plausibility of the HVAC and for its diagrams. create_app() in api.py adds them."""
from __future__ import annotations

import uuid
from functools import lru_cache
from typing import Any, Optional

from fastapi import FastAPI, Query
from pydantic import Field

from . import flow, graph, idf, plausibility, profiles, reconcile, selection
from .api_models import VERSION, resolver
from .body import RequestBody

MINUTES = 1440  # the newest steps of a run that are looked at
LAYOUTS = 20  # models whose drawings somebody moved; the oldest goes first


class LayoutBody(RequestBody):
    network: str = Field(max_length=300, description="An id of /api/model/flow")
    places: dict[str, tuple[float, float]] = Field(max_length=2000, description="Part or group -> column and row. Empty: back to the automatic drawing")
    model_config = {"extra": "forbid"}


@lru_cache(maxsize=4)
def _flow(text: str, root: Any) -> dict[str, Any]:
    return flow.build(idf.Model(text, idf.schema(root)))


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
        stored = revisions.setting("surface_points")
        doc = describe(version, selection.read((stored or {}).get("choice")))
        now = running()
        return {**doc, "decided_at": (stored or {}).get("decided_at"), "active_runs": now, "restart_needed": [r["run_id"] for r in now if doc["applies"] and r["surface_points"].get("id", "auto") != (doc["id"] if stored else "auto")]}

    @app.post("/api/model/points/preview", tags=["models"], dependencies=[may_propose])
    def model_points_preview(body: selection.Choice, version: str = Query("active", description=VERSION)):
        """What a choice would mean for a model. Nothing is stored."""
        return describe(version, body)

    @app.put("/api/model/points", tags=["models"], dependencies=[may_propose])
    def choose_model_points(body: selection.Choice):
        """Keep a choice for every later run. A run that is active keeps the points that it has, and is not started again."""
        doc = describe("active", body)
        if not doc["applies"] or not doc["fits"]:
            raise fail(422, "invalid", doc["why"])
        revisions.set_setting("surface_points", lambda _: {"choice": body.model_dump()})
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
            rows = [r for r in repo.samples(str(run_id)) if r["step_index"] > 0][-MINUTES:]  # the first sample is the state before the first minute
            seen = plausibility.observed(graph.build(m, []), [r["values"] for r in rows], (repo.run(str(run_id)) or {}).get("step_seconds", 60) / 60)
            return {**snap.identity(), **plausibility.join(text, seen), "run_id": str(run_id), "run_steps": len(rows)}
        except (ValueError, OverflowError) as exc:
            raise fail(422, "invalid", str(exc)) from exc

    @app.get("/api/model/flow", tags=["models"])
    def model_flow(version: str = Query("active", description=VERSION)):
        """Air and water of a model as networks: parts, links with the node or connector that proves them, open ends, bypasses and groups of equal branches. places: what somebody moved in the drawing of this very model."""
        if not hasattr(adapter, "prepare"):
            raise fail(501, "not supported", "this engine does not read EnergyPlus models")
        snap = pick(version)
        try:
            doc = _flow(snap.text, adapter.root)
        except (ValueError, OverflowError) as exc:
            raise fail(422, "invalid", str(exc)) from exc
        kept = ((revisions.setting("flow_layout") or {}).get("models") or {}).get(snap.identity()["sha256"], {})
        return {**snap.identity(), **doc, "places": kept}

    @app.put("/api/model/flow/layout", tags=["models"], dependencies=[may_propose])
    def set_flow_layout(body: LayoutBody, version: str = Query("active", description=VERSION)):
        """Keep where parts stand in the drawing of one model. It moves boxes and never a connection, and another model starts with the automatic drawing."""
        doc = model_flow(version)
        net = next((n for n in doc["networks"] if n["id"] == body.network), None)
        if net is None:
            raise fail(404, "not found", "no such network in this model")
        unknown = sorted(set(body.places) - {p["id"] for p in net["parts"]} - {g["id"] for g in net["groups"]})
        if unknown:
            raise fail(422, "invalid", f"this network has no {', '.join(unknown[:3])}")

        def change(old: dict[str, Any]) -> dict[str, Any]:
            models = dict(old.get("models") or {})
            mine = {**models.pop(doc["sha256"], {}), body.network: body.places}
            mine = {k: v for k, v in mine.items() if v}
            models = {**models, **({doc["sha256"]: mine} if mine else {})}
            return {"models": dict(list(models.items())[-LAYOUTS:])}
        revisions.set_setting("flow_layout", change)
        return {"places": model_flow(version)["places"]}
