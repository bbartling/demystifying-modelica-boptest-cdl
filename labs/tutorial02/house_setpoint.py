"""Read heating/cooling setpoints from labs/house.json (or G36 results).

CDL tests need only the setpoints. EnergyPlus does the heat balance; this file
does not compute UA, C, or heater size.

Prefer labs/tutorial00/results/g36_controls.json when present so Lesson 2
uses the same occupied setpoints Lesson 0 tuned. Otherwise house.json.
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LABS = ROOT.parent
HOUSE_JSON = LABS / "house.json"
G36_JSON = LABS / "tutorial00" / "results" / "g36_controls.json"
DEADBAND_K = 0.5


def load_setpoints() -> dict[str, float]:
    """Return heating_setpoint_c, cooling_setpoint_c, and deadband_K."""
    house = json.loads(HOUSE_JSON.read_text(encoding="utf-8"))
    heat = float(house["heating_setpoint_c"])
    cool = float(house["cooling_setpoint_c"])
    source = "labs/house.json"
    if G36_JSON.is_file():
        g36 = json.loads(G36_JSON.read_text(encoding="utf-8"))
        if "heating_setpoint_c" in g36 and "cooling_setpoint_c" in g36:
            heat = float(g36["heating_setpoint_c"])
            cool = float(g36["cooling_setpoint_c"])
            source = "labs/tutorial00/results/g36_controls.json"
    if cool - heat < 1.0:
        raise SystemExit(
            f"FAIL: cooling setpoint {cool} C must be at least 1 K above heating {heat} C"
        )
    return {
        "heating_setpoint_c": heat,
        "cooling_setpoint_c": cool,
        "deadband_K": DEADBAND_K,
        "source": source,
    }


def load_setpoint_C() -> float:
    """Heating setpoint only (kept for older callers)."""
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
        f"Wrote {out / 'HouseData.mo'}: heat={values['heating_setpoint_c']:.1f} C, "
        f"cool={values['cooling_setpoint_c']:.1f} C ({values['source']})"
    )
