"""The route for the shape of a model. create_app() in api.py adds it to the application."""
from __future__ import annotations

import uuid
from functools import lru_cache
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Query
from fastapi.responses import JSONResponse

from . import geometry, idf, imports
from .api_models import VERSION, resolver


@lru_cache(maxsize=4)
def _built(text: str, root: Path) -> dict[str, Any]:
    return geometry.build(idf.Model(text, idf.schema(root)))


def add_routes(app: FastAPI, adapter: Any, revisions: Any, fail: Any) -> None:
    pick = resolver(fail)

    @app.get("/api/model/geometry", tags=["models"])
    def model_geometry(version: str = Query("active", description=VERSION)):
        """Zones, surfaces, windows and shading of a model with world vertices in metres, and what is not drawn. `geometry_id` changes only when the shape does."""
        snap = pick(version)
        if not hasattr(adapter, "prepare"):
            raise fail(501, "not supported", "this engine does not read EnergyPlus models")
        try:
            # Plain JSON data already; a second walk over thousands of vertices would only cost time.
            return JSONResponse({**snap.identity(), **_built(snap.text, adapter.root)})
        except (ValueError, OverflowError) as exc:
            raise fail(422, "invalid", str(exc)) from exc

    @app.get("/api/model/imports/{import_id}/geometry", tags=["models"])
    def import_geometry(import_id: uuid.UUID):
        """The shape of an import before anything is staged: of its converted text if there is one. A text of another version is refused, because its vertices would be read from the wrong fields."""
        try:
            doc = revisions.imported(str(import_id))
        except KeyError as exc:
            raise fail(404, "not found", "no such import") from exc
        if not hasattr(adapter, "prepare"):
            raise fail(501, "not supported", "this engine does not read EnergyPlus models")
        try:
            text = imports.text_of(revisions, doc)
            sha = (doc.get("conversion") or {}).get("sha256") or doc["sha256"]
            return JSONResponse({"selector": f"import:{import_id}", "version_id": sha[:12], "sha256": sha, **_built(text, adapter.root)})
        except (ValueError, OverflowError) as exc:
            raise fail(422, "invalid", str(exc)) from exc
