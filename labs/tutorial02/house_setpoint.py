"""Read the heating setpoint from labs/house.json and write a tiny HouseData.mo.

CDL tests need only the setpoint. EnergyPlus does the heat balance; this file
does not compute UA, C, or heater size.
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
HOUSE_JSON = ROOT.parent / "house.json"


def load_setpoint_C() -> float:
    house = json.loads(HOUSE_JSON.read_text(encoding="utf-8"))
    return float(house["heating_setpoint_c"])


def write_house_data(build_dir: Path) -> float:
    """Write HouseData.mo with TSetC only. Returns the setpoint in C."""
    build_dir.mkdir(parents=True, exist_ok=True)
    tset = load_setpoint_C()
    (build_dir / "HouseData.mo").write_text(
        "package HouseData\n"
        f'  constant Real TSetC = {tset:.6g} "Heating setpoint, C";\n'
        "end HouseData;\n",
        encoding="utf-8",
        newline="\n",
    )
    (build_dir / "house_setpoint.json").write_text(
        json.dumps({"heating_setpoint_C": tset}, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return tset


if __name__ == "__main__":
    out = ROOT / "build"
    value = write_house_data(out)
    print(f"Wrote {out / 'HouseData.mo'} with TSetC = {value:.1f} C")
