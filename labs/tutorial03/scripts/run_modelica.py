"""Compile in isolated build folders, with runtime tau overrides."""
import json
import os
import shutil
import subprocess
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DATA, BUILD = ROOT/"data", ROOT/"build"
MODEL = ROOT/"models"/"RoomWeather.mo"


def find_omc():
    executable = shutil.which("omc")
    if executable:
        return executable
    executable = Path(os.environ.get(
        "OMC_EXE", r"C:\Program Files\OpenModelica1.26.3-64bit\bin\omc.exe"
    ))
    if executable.exists():
        return str(executable)
    raise FileNotFoundError("Cannot find omc. Set OMC_EXE or add omc to PATH.")


def run_variant(executable, name, tau, stop_time):
    work = BUILD/name
    work.mkdir(parents=True, exist_ok=True)
    csv = work/"RoomWeather_res.csv"
    csv.unlink(missing_ok=True)
    house_path = (DATA/"HouseData.mo").resolve().as_posix()
    weather_path = (DATA/"WeatherData.mo").resolve().as_posix()
    model_path = MODEL.resolve().as_posix()
    mos = f'''loadFile("{house_path}");
getErrorString();
loadFile("{weather_path}");
getErrorString();
loadFile("{model_path}");
getErrorString();
checkModel(RoomWeather);
getErrorString();
simulate(RoomWeather, startTime=0, stopTime={stop_time},
  numberOfIntervals={stop_time//60}, tolerance=1e-8,
  method="dassl", outputFormat="csv",
  simflags="-override=tau={tau:.12g}");
getErrorString();
'''
    (work/"simulate.mos").write_text(mos, encoding="utf-8")
    process = subprocess.run(
        [executable, "simulate.mos"], cwd=work,
        capture_output=True, text=True, errors="replace",
    )
    transcript = process.stdout+"\n"+process.stderr
    (work/"compiler.log").write_text(transcript, encoding="utf-8")
    print(transcript, flush=True)
    if process.returncode != 0 or "LOG_SUCCESS" not in transcript or not csv.exists():
        raise RuntimeError(f"OMC {name} failed; inspect {work/'compiler.log'}")
    result = pd.read_csv(csv)
    if result.empty or abs(float(result["time"].iloc[-1])-stop_time) > 0.001:
        raise RuntimeError(f"Incomplete result from {name}")
    print(f"PASS: {name}: {len(result)} results; tau={tau:.3f}s")


def main():
    parameters = json.loads((DATA/"calibration.json").read_text(encoding="utf-8"))
    weather = pd.read_csv(DATA/"weather.csv")
    dt = float(weather["time"].diff().dropna().iloc[0])
    stop_time = int(weather["time"].iloc[-1] + dt)
    if stop_time <= 0 or stop_time % 60:
        raise RuntimeError("Invalid Modelica stop time")
    executable = find_omc()
    run_variant(executable, "baseline", parameters["baseline_tau_seconds"], stop_time)
    run_variant(executable, "calibrated", parameters["optimal_tau_seconds"], stop_time)


if __name__ == "__main__":
    main()
