"""Which surfaces of a building get points, chosen by a person and written down with every run.

A small building has a point for both faces of every surface. A large one would have thousands, and each is read, stored and sent in every
minute. So a choice is made: by zone, type, orientation and construction, or by name. What a choice costs is said before it is used, nothing
is cut off in silence, and a run keeps the points that it was started with.
"""
from __future__ import annotations

import hashlib
import json
import os
from typing import Any, Iterable, Literal, Mapping

from pydantic import Field, model_validator

from . import geometry
from .body import RequestBody
from .graph import AUTO_SURFACES
from .idf import Model

MAX_FACES = 2000  # points of surfaces in one run, inside and outside counted apart; examples/buildings/measure.py measures what they cost
LAB_FACES = 4000  # at most this many when somebody sets TWIN_LAB_SURFACE_POINTS to test a larger number
MINUTES = 1440
COMPASS = ("north", "northeast", "east", "southeast", "south", "southwest", "west", "northwest")
GROUPS = {"wall": ("wall",), "roof": ("roof",), "ceiling": ("ceiling",), "floor": ("floor",), "window": ("window", "glazeddoor", "tubulardaylightdome", "tubulardaylightdiffuser"), "door": ("door",)}


class Choice(RequestBody):
    """`chosen` takes every surface that fits all filters that are not empty, and those named in `surfaces`."""
    mode: Literal["auto", "all", "none", "chosen"] = Field("auto", description=f"auto: all walls, roofs and floors of a building with at most {AUTO_SURFACES} of them, else none")
    zones: list[str] = Field([], max_length=2000)
    types: list[Literal["wall", "roof", "ceiling", "floor", "window", "door"]] = []
    orientations: list[Literal["north", "northeast", "east", "southeast", "south", "southwest", "west", "northwest", "up", "down"]] = []
    constructions: list[str] = Field([], max_length=2000)
    outside: bool = Field(False, description="Only surfaces that face outdoor air or the ground")
    surfaces: list[str] = Field([], max_length=LAB_FACES)
    sides: list[Literal["inside", "outside"]] = Field(["inside", "outside"], min_length=1)
    model_config = {"extra": "forbid"}

    @model_validator(mode="after")
    def says_something(self) -> "Choice":
        if self.mode == "chosen" and not (self.zones or self.types or self.orientations or self.constructions or self.surfaces or self.outside):
            raise ValueError("choose at least one zone, type, orientation, construction or surface, or use the mode all or none")
        return self


def limit() -> int:
    """Points of surfaces that one run may have. ValueError when the setting for tests is no number that can be used."""
    named = os.environ.get("TWIN_LAB_SURFACE_POINTS", "").strip()
    if not named:
        return MAX_FACES
    if not named.isascii() or not named.isdigit() or not MAX_FACES < int(named) <= LAB_FACES:
        raise ValueError(f"TWIN_LAB_SURFACE_POINTS is {named!r}; it takes a whole number above {MAX_FACES} and up to {LAB_FACES}")
    return int(named)


def direction(azimuth: float | None, tilt: float) -> str:
    """The way a surface looks from its zone. Steeper than 45 degrees counts as a wall."""
    if azimuth is None or tilt < 45 or tilt > 135:
        return "up" if tilt < 90 else "down"
    return COMPASS[int((azimuth + 22.5) // 45) % 8]


def catalogue(model: Model) -> list[dict[str, Any]]:
    """Every surface, window and door that could have points, in the order of the model."""
    shape = geometry.build(model)
    if shape["truncated"]:
        raise ValueError(f"the model has {sum(shape['totals'].values())} surfaces, windows and shades, more than the {geometry.MAX_SURFACES} that can be listed")
    out = []
    parents = {s["name"].casefold(): s for s in shape["surfaces"]}
    for row in (*shape["surfaces"], *shape["fenestration"]):
        kind = row["type"].casefold().replace(" ", "")
        host = parents.get(row.get("parent", "").casefold(), row)
        out.append({"name": row["name"], "zone": row["zone"], "type": next((g for g, words in GROUPS.items() if kind in words), "wall"), "construction": row.get("construction", ""),
                    "orientation": direction(row.get("azimuth"), row["tilt"]), "outside": host.get("boundary", "").casefold() not in ("surface", "zone", "space", "adiabatic"), "area_m2": row["area_m2"], "opening": "parent" in row})
    return out


def _counts(rows: Iterable[Mapping[str, Any]]) -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = {"zone": {}, "type": {}, "orientation": {}, "construction": {}}
    for row in rows:
        for key, group in out.items():
            group[row[key]] = group.get(row[key], 0) + 1
    return out


def resolve(model: Model, choice: Choice, other_points: Iterable[str] = ()) -> dict[str, Any]:
    """What a choice means for this text, what it costs, and what it names that is not there. The same text and choice give the same answer."""
    rows = catalogue(model)
    low = lambda names: {n.casefold() for n in names}
    zones, constructions, named = low(choice.zones), low(choice.constructions), low(choice.surfaces)
    if choice.mode == "all":
        taken = rows
    elif choice.mode == "none":
        taken = []
    elif choice.mode == "auto":
        solid = [r for r in rows if not r["opening"]]
        taken = solid if len(solid) <= AUTO_SURFACES else []
    else:
        filters = bool(zones or constructions or choice.types or choice.orientations or choice.outside)
        taken = [r for r in rows if r["name"].casefold() in named or (filters and (not zones or r["zone"].casefold() in zones) and (not constructions or r["construction"].casefold() in constructions)
                 and (not choice.types or r["type"] in choice.types) and (not choice.orientations or r["orientation"] in choice.orientations) and (not choice.outside or r["outside"]))]
    known = {"zones": low(r["zone"] for r in rows), "constructions": low(r["construction"] for r in rows), "surfaces": low(r["name"] for r in rows)}
    missing = {key: sorted(n for n in getattr(choice, key) if n.casefold() not in there) for key, there in known.items()} if choice.mode == "chosen" else {}
    faces = [{"name": r["name"], "sides": sorted(set(choice.sides))} for r in taken]
    points, most = sum(len(f["sides"]) for f in faces), limit()
    others = list(other_points)
    # One minute is one JSON row: a name, a number of about 18 digits and four signs for each point.
    per_minute = sum((len(f["name"]) + 40) * len(f["sides"]) for f in faces)
    base = sum(len(n) + 24 for n in others)
    out = {"choice": choice.model_dump(), "faces": faces, "surfaces": len(faces), "points": points, "of_surfaces": len(rows), "missing": {k: v for k, v in missing.items() if v},
           "by": _counts(taken), "available": _counts(rows),
           "cost": {"other_points": len(others), "bytes_a_minute": per_minute, "mb_a_simulated_day": round(per_minute * MINUTES / 1e6, 1), "mb_a_day_with_the_others": round((per_minute + base) * MINUTES / 1e6, 1)},
           "limit": most, "limit_is": "raised for a test on this server" if most > MAX_FACES else "default", "fits": points <= most}
    out["id"] = hashlib.sha256(json.dumps(faces, separators=(",", ":")).encode()).hexdigest()[:12]
    if not out["fits"]:
        out["why"] = f"{len(faces)} surfaces with {' and '.join(sorted(set(choice.sides)))} have {points} points, more than the {most} that one run may have for surfaces. Choose fewer zones, types or sides; nothing is left out by itself"
    elif choice.mode == "auto" and not faces and rows:
        out["why"] = f"{sum(not r['opening'] for r in rows)} surfaces are more than {AUTO_SURFACES}, so none has points until somebody chooses"
    elif choice.mode == "chosen" and not faces:
        out["why"] = "no surface fits this choice"
    return out


def read(raw: Mapping[str, Any] | None) -> Choice:
    """A choice from a stored record or the settings of a run. The message of a wrong one is short, because a person reads it."""
    try:
        return Choice.model_validate(raw or {})
    except ValueError as exc:
        found = exc.errors()[0] if hasattr(exc, "errors") else {"msg": str(exc), "loc": ()}
        raise ValueError(f"surface_points{''.join('.' + str(p) for p in found['loc'])}: {found['msg'].removeprefix('Value error, ')}") from exc
