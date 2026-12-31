"""Which drawing belongs to a model. The viewer has one 3D house and one schematic; both show the bundled house and nothing else."""
from __future__ import annotations

import re
from functools import lru_cache
from typing import Any

from . import idf, model

HOUSE = "bundled_house"
_GEOMETRY = re.compile(r"(globalgeometryrules|geometrytransform|zone|space|(wall|roofceiling|floor):detailed|buildingsurface:detailed|fenestrationsurface:detailed|(wall|roof|ceiling|floor|window|door|glazeddoor|shading)(:.*)?|roofceiling:.*)$")
# Fields that are no part of the shape: constructions, and the convection methods of a zone.
_NO_SHAPE = {"zone": (10, 11), "buildingsurface:detailed": (2,), "fenestrationsurface:detailed": (2,), "wall:detailed": (1,), "roofceiling:detailed": (1,), "floor:detailed": (1,)}


def _word(value: str) -> str:
    try:
        return repr(float(value))
    except ValueError:
        return value.strip().casefold()


def _shape(text: str) -> tuple:
    """Everything that decides where a surface is and which zone it belongs to. Constructions, names of schedules and HVAC do not."""
    out = []
    for item in idf.parse(text):
        name = item.kind.casefold()
        if name == "building":
            out.append((name, _word(item.fields[1]) if len(item.fields) > 1 else ""))
        elif _GEOMETRY.match(name):
            words = [_word(v) for i, v in enumerate(item.fields) if i not in _NO_SHAPE.get(name, ())]
            while words and not words[-1]:  # a blank field at the end is the same as none
                words.pop()
            out.append((name, *words))
    return tuple(sorted(out))


@lru_cache(maxsize=32)
def of(text: str) -> dict[str, Any]:
    """`kind` is bundled_house or None. None means: show the shape from GET /api/model/geometry, never the picture of the house."""
    try:
        same = _shape(text) == _shape(model.calibrated_idf())
        zones = [i.fields[0] for i in idf.parse(text) if i.kind.casefold() == "zone" and i.fields]
    except ValueError as exc:
        return {"kind": None, "zones": [], "reason": f"the model could not be read: {exc}"}
    return {"kind": HOUSE if same else None, "zones": zones,
            "reason": "zones and surfaces are those of the bundled house" if same else "zones or surfaces differ from the bundled house, so the furnished drawing of the house does not fit. GET /api/model/geometry has the shape of any building"}
