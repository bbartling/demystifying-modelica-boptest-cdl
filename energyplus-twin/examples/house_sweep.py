"""Regenerate the viewer's discrete, offline house experiment with EnergyPlus 26.1."""
from __future__ import annotations

import argparse
import csv
import hashlib
import itertools
import json
import re
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
OUT = APP / "viewer/src/lab/house.json"
AXES = [[0.15, 0.39, 0.8], [4, 8, 12], [2, 6, 10]]
CASES = {
    "Reference": "",
    "Analytical zone air": "ZoneAirHeatBalanceAlgorithm,AnalyticalSolution,No,No;",
    "Euler zone air": "ZoneAirHeatBalanceAlgorithm,EulerMethod,No,No;",
    "Adaptive indoor convection": "SurfaceConvectionAlgorithm:Inside,AdaptiveConvectionAlgorithm;",
    "Adaptive outdoor convection": "SurfaceConvectionAlgorithm:Outside,AdaptiveConvectionAlgorithm;",
    "Finite difference conduction": "HeatBalanceAlgorithm,ConductionFiniteDifference;",
}


def house(text, ach, lights, plugs):
    for name, field, value in (("ZoneInfiltration:DesignFlowRate", 8, ach),
                               ("Lights", 6, lights), ("ElectricEquipment", 6, plugs)):
        def replace(match):
            fields = match.group().split(",")
            float(fields[field])  # refuse an unexpected fixture layout
            fields[field] = f" {value}"
            return ",".join(fields)
        text, n = re.subn(rf"(?m)^{name},[^;]+", replace, text)
        if n != 1:
            raise ValueError(f"Expected one {name}")
    return text


def run(exe, weather, text):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        path = root / "house.idf"
        path.write_text(text + "\nOutputControl:Files,Yes;", encoding="utf-8")
        result = subprocess.run([str(exe), "-w", str(weather), "-d", tmp, str(path)],
                                cwd=tmp, capture_output=True, timeout=240)
        err = (root / "eplusout.err").read_text(errors="replace")
        if result.returncode or "** Severe" in err or "Timestep is set to" in err:
            raise RuntimeError(err[-2400:])
        monthly, temps = [0.0] * 12, []
        with (root / "eplusout.csv").open(newline="") as stream:
            reader = csv.DictReader(stream)
            meter, zone = [next(k for k in reader.fieldnames if key in k) for key in
                           ("Electricity:Facility", "Zone Mean Air Temperature")]
            for row in reader:
                monthly[int(row["Date/Time"].split("/")[0]) - 1] += float(row[meter]) / 3.6e6
                temps.append(float(row[zone]))
        if len(temps) != 8760:
            raise ValueError("Expected a complete non-leap year of hourly reports")
        return [round(n, 2) for n in monthly], temps, len(re.findall(r"^\s*\*\* Warning \*\*", err, re.M))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("engine", type=Path, help="EnergyPlus 26.1 executable")
    parser.add_argument("--workers", type=int, default=3)
    args = parser.parse_args()
    exe = args.engine.resolve()
    doc = json.loads((APP / "data/guideline14.json").read_text())
    text = (APP / "model/house.idf").read_text(encoding="utf-8")
    if hashlib.sha256(text.encode()).hexdigest() != doc["model"]["idf_sha256"]:
        raise ValueError("Use a clean calibrated house checkout")
    if "26.1." not in subprocess.check_output([str(exe), "--version"], text=True):
        raise ValueError("Use EnergyPlus 26.1")
    weather = exe.parent / "WeatherData" / doc["model"]["weather_file"]
    grid = list(itertools.product(*AXES))
    jobs = [house(text, *p) for p in grid]
    cases = [(label, step, extra) for label, extra in CASES.items() for step in
             ([4, 12, 20, 60] if label == "Reference" else [20])]
    jobs += [text.replace("Timestep,4;", f"Timestep,{step};") + "\n" + extra for _, step, extra in cases]
    with ThreadPoolExecutor(args.workers) as pool:
        results = list(pool.map(lambda source: run(exe, weather, source), jobs))
    reference = results[len(grid) + 2][1]
    data = {"idf": doc["model"]["idf_sha256"], "weather": weather.name,
            "epw": hashlib.sha256(weather.read_bytes()).hexdigest(), "axes": AXES,
            "bills": [r["bill_kwh"] for r in doc["months"]],
            "grid": [{"inputs": p, "months": r[0], "warnings": r[2]} for p, r in zip(grid, results)],
            "physics": [{"name": label, "minutes": 60 // step, "kwh": round(sum(months), 2),
                         "maxZoneDelta": round(max(abs(a-b) for a, b in zip(temps, reference)), 4),
                         "warnings": warnings}
                        for (label, step, _), (months, temps, warnings) in zip(cases, results[len(grid):])]}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
