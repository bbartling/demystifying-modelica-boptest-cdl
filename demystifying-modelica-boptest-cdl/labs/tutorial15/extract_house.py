"""Write a short house extract for agents: json fields plus optional IDF keyword samples."""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LABS = ROOT.parent
HOUSE = LABS / "house.json"
OUT = ROOT / "results" / "house_extract.json"
REPO = ROOT.parents[2]
IDF_CANDIDATES = (
    REPO / "energyplus-twin" / "model" / "house.idf",
    LABS / "tutorial01" / "results" / "house.idf",
    LABS / "tutorial00" / "results" / "baseline.idf",
)


def idf_snippets(path: Path) -> dict[str, str]:
    text = path.read_text(encoding="utf-8", errors="replace")
    keys = ("Building,", "Zone,", "Material,", "WindowMaterial:", "People,", "Lights,")
    out: dict[str, str] = {}
    for key in keys:
        match = re.search(rf"{re.escape(key)}[^\n]*", text)
        if match:
            out[key] = match.group(0)[:240]
    return out


def main() -> None:
    data = json.loads(HOUSE.read_text(encoding="utf-8"))
    report = {
        "source": "labs/house.json",
        "geometry_m": {
            "length": data["length_m"],
            "width": data["width_m"],
            "height": data["height_m"],
        },
        "envelope": {
            "wall_rsi": data["wall_rsi"],
            "ceiling_rsi": data["ceiling_rsi"],
            "infiltration_ach": data["infiltration_ach"],
            "window": data["window"],
        },
        "internal_gains_w_m2": {
            "lights": data["lights_w_m2"],
            "equipment": data["equipment_w_m2"],
        },
        "setpoints_c": {
            "heat": data["heating_setpoint_c"],
            "cool": data["cooling_setpoint_c"],
        },
        "weather_file": data["weather_file"],
        "energyplus_engineering_reference_terms": [
            "Conduction through opaque and transparent layers",
            "Thermal mass / heat capacity in each layer",
            "Convection (inside and outside)",
            "Solar radiation (beam, diffuse, interior distribution)",
            "Long-wave (infrared) radiation exchange",
            "Infiltration and ventilation",
            "Internal sensible and latent gains",
            "HVAC / plant (here: packaged heat pump in EnergyPlus, ideal limits in Modelica stage 5)",
        ],
        "ashrae_140_note": "ASHRAE Standard 140 compares test-case results across simulation tools; use it when you doubt the engine, not as a substitute for site calibration.",
        "idf_cross_check": None,
    }
    for candidate in IDF_CANDIDATES:
        if candidate.is_file():
            report["idf_cross_check"] = {
                "path": str(candidate.relative_to(REPO)) if candidate.is_relative_to(REPO) else str(candidate),
                "snippets": idf_snippets(candidate),
            }
            break
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()