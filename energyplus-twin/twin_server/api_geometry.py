"""The route for the shape of a model. create_app() in api.py adds it to the application."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Query
from fastapi.responses import JSONResponse

from . import geometry, idf
from .api_models import VERSION, resolver


@lru_cache(maxsize=4)
def _built(text: str, root: Path) -> dict[str, Any]:
    return geometry.build(idf.Model(text, idf.schema(root)))


def add_routes(app: FastAPI, adapter: Any, fail: Any) -> None:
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
