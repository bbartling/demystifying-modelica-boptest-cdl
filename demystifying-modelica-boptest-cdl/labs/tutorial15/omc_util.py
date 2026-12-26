"""OpenModelica helpers for Lesson 15."""
from __future__ import annotations

import csv
import os
import subprocess
from pathlib import Path

from openmodelica_paths import find_omc

ROOT = Path(__file__).resolve().parent
MODELS = ROOT / "LittleHouse"
BUILD = ROOT / "build"
LESSON02 = ROOT.parent / "tutorial02"
THERMOSTAT = LESSON02 / "models" / "HeatingThermostat.mo"

STAGE_FILES = (
    "FluxFromVariable.mo",
    "EdgeSchedule.mo",
    "Stage01_LumpedFreeFloat.mo",
    "Stage02_WallCapacitance.mo",
    "Stage03_InfiltrationGains.mo",
    "Stage04_SolarWindow.mo",
    "Stage05_IdealHVAC.mo",
    "Stage06_Plant.mo",
    "Stage06_DetailedFreeFloat.mo",
    "Stage06_Cosim.mo",
    "Stage06_ExternalSchedule.mo",
    "Stage06_ModelicaOnly.mo",
    "Stage06_MixedAirReference.mo",
)


def model_sources(model: str | None = None) -> tuple[Path, ...]:
    params = MODELS / "Data.mo"
    if not params.is_file():
        raise FileNotFoundError(f"Run derive_parameters.py first ({params})")
    base: list[Path] = [MODELS / "package.mo", MODELS / "Data.mo"]
    if model is None or "CDLStandalone" in (model or ""):
        extras = [THERMOSTAT, MODELS / "Stage05_CDLStandalone.mo"]
        return tuple(base + [MODELS / n for n in STAGE_FILES] + extras)
    if model and "ExternalSchedule" in model:
        impl = MODELS / "EdgeScheduleImpl.mo"
        if impl.is_file():
            base.append(impl)
    for name in STAGE_FILES:
        base.append(MODELS / name)
        if name.endswith(".mo") and name[:-3] in (model or ""):
            break
    if model and ("ModelicaOnly" in model or "CDLStandalone" in model):
        base.append(THERMOSTAT)
    if model and "ModelicaOnly" in model:
        path = MODELS / "Stage06_ModelicaOnly.mo"
        if path not in base:
            base.append(path)
    if model and "ExternalSchedule" in model:
        path = MODELS / "Stage06_ExternalSchedule.mo"
        if path not in base:
            base.append(path)
    return tuple(dict.fromkeys(base))


def _override_flags(model: str, parameters: dict[str, float] | None) -> str:
    if not parameters:
        return ""
    assignments = []
    for key, value in parameters.items():
        path = key if "." in key else f"{model}.{key}"
        assignments.append(f"{path}={value}")
    return "-override " + ",".join(assignments)


def simulate(
    model: str,
    *,
    stop: float,
    intervals: int,
    start: float = 0.0,
    work_name: str | None = None,
    parameters: dict[str, float | bool] | None = None,
) -> list[dict[str, str]]:
    omc = find_omc()
    work = BUILD / (work_name or model.replace(".", "_"))
    work.mkdir(parents=True, exist_ok=True)
    prefix = model.split(".")[-1]
    result = work / f"LittleHouse.{prefix}_res.csv"
    alt = work / f"{model}_res.csv"
    result.unlink(missing_ok=True)
    loads = "".join(f'loadFile("{p.as_posix()}");\ngetErrorString();\n' for p in model_sources(model))
    float_params = {k: float(v) for k, v in (parameters or {}).items()}
    flags = _override_flags(model, float_params or None)
    extras = "-alarm=0"
    simflags = f"{flags} {extras}".strip() if flags else extras
    script = f"""loadModel(Buildings, {{"13.0.1"}});
getErrorString();
{loads}simulate({model}, startTime={start}, stopTime={stop},
  numberOfIntervals={intervals}, outputFormat="csv", tolerance=1e-6{f', simflags="{simflags}"' if simflags else ""});
getErrorString();
"""
    (work / "simulate.mos").write_text(script, encoding="utf-8", newline="\n")
    proc = subprocess.run(
        [omc, "simulate.mos"],
        cwd=work,
        capture_output=True,
        text=True,
        errors="replace",
    )
    log = proc.stdout + "\n" + proc.stderr
    (work / "compiler.log").write_text(log, encoding="utf-8", newline="\n")
    if not result.is_file() and alt.is_file():
        result = alt
    if proc.returncode != 0 or "LOG_SUCCESS" not in log or not result.is_file():
        raise RuntimeError(f"Modelica simulate failed for {model}; see {work / 'compiler.log'}")
    with result.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))