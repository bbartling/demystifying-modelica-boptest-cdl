"""Read heating/cooling setpoints from labs/house.json (optionally G36 results).

CDL tests need only the setpoints. EnergyPlus does the heat balance; this file
does not compute UA, C, or heater size.

`load_house_setpoints()` always reads labs/house.json — use this in unit tests
and for tracked Lesson 4 defaults so generated g36_controls.json cannot drift
committed files.

`load_setpoints()` prefers labs/tutorial00/results/g36_controls.json when present
so live Lesson 2/0 hand-off uses the tuned occupied setpoints.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

from cdl_mo import hysteresis_band_k

ROOT = Path(__file__).resolve().parent
LABS = ROOT.parent
HOUSE_JSON = LABS / "house.json"
G36_JSON = LABS / "tutorial00" / "results" / "g36_controls.json"
DEADBAND_K = hysteresis_band_k()  # legacy key stores the hysteresis half-width


def load_house_setpoints() -> dict[str, float]:
    """Documented defaults from labs/house.json only (never G36 results)."""
    house = json.loads(HOUSE_JSON.read_text(encoding="utf-8"))
    heat = float(house["heating_setpoint_c"])
    cool = float(house["cooling_setpoint_c"])
    if not (math.isfinite(heat) and math.isfinite(cool)) or cool - heat < 1.0:
        raise SystemExit(
            f"FAIL: cooling setpoint {cool} C must be at least 1 K above heating {heat} C"
        )
    return {
        "heating_setpoint_c": heat,
        "cooling_setpoint_c": cool,
        "deadband_K": DEADBAND_K,
        "source": "labs/house.json",
    }


def load_setpoints(*, prefer_g36: bool = True) -> dict[str, float]:
    """Return heating_setpoint_c, cooling_setpoint_c, and deadband_K.

    When prefer_g36 is True and g36_controls.json exists, use those values.
    """
    values = load_house_setpoints()
    if prefer_g36 and G36_JSON.is_file():
        g36 = json.loads(G36_JSON.read_text(encoding="utf-8"))
        if "heating_setpoint_c" in g36 and "cooling_setpoint_c" in g36:
            heat = float(g36["heating_setpoint_c"])
            cool = float(g36["cooling_setpoint_c"])
            if not (math.isfinite(heat) and math.isfinite(cool)) or cool - heat < 1.0:
                raise SystemExit(
                    f"FAIL: G36 cooling setpoint {cool} C must be at least 1 K "
                    f"above heating {heat} C"
                )
            return {
                "heating_setpoint_c": heat,
                "cooling_setpoint_c": cool,
                "deadband_K": DEADBAND_K,
                "source": "labs/tutorial00/results/g36_controls.json",
            }
        raise SystemExit(f"FAIL: {G36_JSON} is missing heating or cooling setpoints")
    return values


def load_setpoint_C() -> float:
    """Heating setpoint only (kept for older callers). Prefers G36 when present."""
    return float(load_setpoints()["heating_setpoint_c"])


def write_house_data(build_dir: Path) -> dict[str, float]:
    """Write HouseData.mo with heat and cool setpoints. Returns the setpoint dict."""
    build_dir.mkdir(parents=True, exist_ok=True)
    values = load_setpoints()
    heat = values["heating_setpoint_c"]
    cool = values["cooling_setpoint_c"]
    (build_dir / "HouseData.mo").write_text(
        "package HouseData\n"
        f'  constant Real TSetHeatC = {heat:.6g} "Heating setpoint, C";\n'
        f'  constant Real TSetCoolC = {cool:.6g} "Cooling setpoint, C";\n'
        f'  constant Real TSetC = TSetHeatC "Alias of heating setpoint, C";\n'
        "end HouseData;\n",
        encoding="utf-8",
        newline="\n",
    )
    payload = {
        "heating_setpoint_C": heat,
        "cooling_setpoint_C": cool,
        "deadband_K": values["deadband_K"],
        "source": values["source"],
    }
    (build_dir / "house_setpoint.json").write_text(
        json.dumps(payload, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return values


if __name__ == "__main__":
    out = ROOT / "build"
    values = write_house_data(out)
    print(
        f"Wrote {out / 'HouseData.mo'}: heat={values['heating_setpoint_c']:g} C, "
        f"cool={values['cooling_setpoint_c']:g} C ({values['source']})"
    )
