#!/usr/bin/env python3
"""Lesson 15: staged Modelica house vs EnergyPlus, external CDL, Guideline 14 on synthetic data."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def ci_skip() -> bool:
    return os.environ.get("LESSON15_CI_SKIP", "").strip() in ("1", "true", "yes")


def have_tool(name: str) -> bool:
    return shutil.which(name) is not None


def require_tools() -> None:
    missing = []
    if not have_tool("omc"):
        missing.append("OpenModelica (omc) + Buildings 13.0.1")
    if missing:
        if ci_skip():
            print(f"SKIP (LESSON15_CI_SKIP): {', '.join(missing)}")
            raise SystemExit(0)
        raise SystemExit(f"FAIL: missing tools: {', '.join(missing)}")


def have_energyplus() -> bool:
    try:
        sys.path.insert(0, str(ROOT.parent / "tutorial00"))
        from run_energyplus import find_install  # noqa: WPS433

        find_install()
        return True
    except Exception:
        return False


def run_py(script: str) -> None:
    subprocess.run([sys.executable, str(ROOT / script)], check=True, cwd=ROOT)


def simulate_buildings_carnot() -> None:
    from omc_util import ROOT as omc_root  # noqa: WPS433
    import subprocess

    work = ROOT / "build" / "Carnot_y_smoke"
    work.mkdir(parents=True, exist_ok=True)
    script = """loadModel(Buildings, {"13.0.1"});
getErrorString();
simulate(Buildings.Fluid.HeatPumps.Examples.Carnot_y, stopTime=3600, numberOfIntervals=6, tolerance=1e-5);
getErrorString();
"""
    (work / "run.mos").write_text(script, encoding="utf-8")
    proc = subprocess.run(["omc", "run.mos"], cwd=work, capture_output=True, text=True)
    log = proc.stdout + proc.stderr
    if proc.returncode != 0 or "LOG_SUCCESS" not in log:
        raise RuntimeError(f"Buildings.Fluid.HeatPumps.Examples.Carnot_y smoke failed; see {work}")


def main() -> int:
    require_tools()
    print("LESSON 15 STEP 1/8: derive parameters + house extract", flush=True)
    run_py("derive_parameters.py")
    run_py("sync_viewer_sources.py")
    run_py("extract_house.py")

    print("\nLESSON 15 STEP 2/8: compile + simulate staged RC models (all stages)", flush=True)
    from omc_util import simulate  # noqa: WPS433

    staged = (
        "LittleHouse.Stage01_LumpedFreeFloat",
        "LittleHouse.Stage02_WallCapacitance",
        "LittleHouse.Stage03_InfiltrationGains",
        "LittleHouse.Stage04_SolarWindow",
        "LittleHouse.Stage05_IdealHVAC",
    )
    for model in staged:
        rows = simulate(model, stop=255600, intervals=71)
        print(f"PASS: {model} ({len(rows)} rows)")

    print("\nLESSON 15 STEP 3/8: CDL standalone + detailed Buildings plant", flush=True)
    rows = simulate("LittleHouse.Stage05_CDLStandalone", stop=255600, intervals=71)
    print(f"PASS: Stage05_CDLStandalone ({len(rows)} rows)")
    rows = simulate("LittleHouse.Stage06_ModelicaOnly", stop=255600, intervals=71)
    print(f"PASS: Stage06_ModelicaOnly MixedAir ({len(rows)} rows)")
    simulate("LittleHouse.Stage06_MixedAirReference", stop=86400, intervals=24)
    print("PASS: Stage06_MixedAirReference (Buildings example smoke)")
    simulate_buildings_carnot()
    print("PASS: Buildings.Fluid.HeatPumps.Examples.Carnot_y smoke")

    if not have_energyplus():
        if ci_skip():
            print("SKIP EnergyPlus steps (LESSON15_CI_SKIP)")
            print("\nPASS: Lesson 15 partial (no EnergyPlus)")
            return 0
        raise SystemExit("FAIL: EnergyPlus 26.1 required (set ENERGYPLUS_DIR or install)")

    print("\nLESSON 15 STEP 4/8: free-float compare (EnergyPlus vs detailed Modelica)", flush=True)
    run_py("compare_freefloat.py")

    print("\nLESSON 15 STEP 5/8: synthetic Guideline 14 reference + calibration", flush=True)
    run_py("generate_synthetic_reference.py")
    # Full annual calibration: unset LESSON15_FAST_CALIBRATION or set to 0. Smoke/CI may set LESSON15_FAST_CALIBRATION=1.
    run_py("calibrate_synthetic.py")

    print("\nLESSON 15 STEP 6/8: external CDL co-sim + detailed replay", flush=True)
    run_py("cdl_cosim.py")

    print("\nLESSON 15 STEP 7/8: Modelica-only detailed finale", flush=True)
    rows = simulate("LittleHouse.Stage06_ModelicaOnly", stop=255600, intervals=71)
    print(f"PASS: Modelica-only finale ({len(rows)} rows)")

    print("\nLESSON 15 STEP 8/8: plots + validation", flush=True)
    run_py("make_plots.py")
    run_py("validation.py")

    print("\nPASS: Lesson 15 complete.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())