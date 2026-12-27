"""Read global heat-transfer settings from an IDF using EnergyPlus 26.1 defaults.

Defaults and field positions are from the EnergyPlus 26.1 Energy+.idd.
Surface- and zone-specific objects may override these global settings.
"""
from __future__ import annotations

import re

from . import model

# Label, object, zero-based field index after object type, IDD default, explanation.
FIELDS = (
    ("Surface heat balance", "HeatBalanceAlgorithm", 0, "ConductionTransferFunction",
     "Global opaque surface heat-balance solution algorithm."),
    ("Zone air heat balance", "ZoneAirHeatBalanceAlgorithm", 0, "ThirdOrderBackwardDifference",
     "Global method for solving the zone air heat balance."),
    ("Inside convection", "SurfaceConvectionAlgorithm:Inside", 0, "TARP",
     "Default indoor surface convection correlation for all zones."),
    ("Outside convection", "SurfaceConvectionAlgorithm:Outside", 0, "DOE-2",
     "Default outdoor surface convection correlation."),
    ("Solar distribution", "Building", 5, "FullExterior",
     "Distribution of solar radiation and treatment of exterior shading."),
    ("Maximum warmup", "Building", 6, "25",
     "Maximum warmup days used to reach convergence."),
    ("Minimum warmup", "Building", 7, "1",
     "Minimum warmup days before convergence can end warmup."),
    ("Load convergence tolerance", "Building", 3, "0.04",
     "Convergence check on peak heating and cooling loads between warmup days."),
    ("Temperature convergence tolerance", "Building", 4, "0.4",
     "Change in temperature between warmup days, in delta °C."),
    ("Zone timesteps per hour", "Timestep", 0, "6",
     "Declared zone heat-balance timesteps per hour. Live runs override this with the live timestep."),
    ("Shading calculation", "ShadowCalculation", 0, "PolygonClipping",
     "Global method for calculating surface shading."),
    ("Shading update method", "ShadowCalculation", 1, "Periodic",
     "Method for scheduling shading calculations."),
    ("Shading update frequency", "ShadowCalculation", 2, "20",
     "Update frequency in days when the shading update method is Periodic."),
)


def describe(idf: str, engine_version: str) -> dict:
    """Report declared fields and IDD defaults without running EnergyPlus."""
    clean = re.sub(r"!.*", "", idf)
    objects = {}
    for chunk in clean.split(";"):
        fields = [field.strip() for field in chunk.split(",")]
        if fields and fields[0]:
            objects.setdefault(fields[0].casefold(), fields[1:])
    settings = []
    for label, obj, index, default, description in FIELDS:
        fields = objects.get(obj.casefold(), [])
        value = fields[index] if index < len(fields) else ""
        settings.append({
            "label": label, "object": obj, "value": value or default,
            "source": "IDF" if value else "EnergyPlus 26.1 default",
            "description": description,
        })
    return {
        "sha256": model.sha256(idf), "engine_version": engine_version,
        "live_step_seconds": 3600 // model.STEPS_PER_HOUR, "settings": settings,
    }
