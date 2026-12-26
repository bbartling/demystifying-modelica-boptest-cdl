"""OpenModelica helpers for Lesson 15."""
from __future__ import annotations

import csv
import glob
import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MODELS = ROOT / "LittleHouse"
BUILD = ROOT / "build"
LESSON02 = ROOT.parent / "tutorial02"
THERMOSTAT = LESSON02 / "models" / "HeatingThermostat.mo"


def find_omc() -> str:
    executable = os.environ.get("OMC_EXE") or shutil.which("omc")
    if executable and Path(executable).exists():
        return str(executable)
    for pattern in ("/usr/bin/omc", "/usr/local/bin/omc"):
        if Path(pattern).is_file():
            return pattern
    raise FileNotFoundError("OpenModelica (omc) not found. Set OMC_EXE or install OpenModelica.")


STAGE_FILES = (
    "Stage01_LumpedFreeFloat.mo",
    "Stage02_WallCapacitance.mo",
    "Stage03_InfiltrationGains.mo",
    "Stage04_SolarWindow.mo",
    "Stage05_IdealHVAC.mo",
    "Stage06_DetailedBuildings.mo",
    "Stage06_DetailedFreeFloat.mo",
    "EdgeSchedule.mo",
    "EdgeScheduleImpl.mo",
    "Stage06_ExternalSchedule.mo",
    "Stage06_ModelicaOnly.mo",
)


def model_sources(model: str | None = None) -> tuple[Path, ...]:
    params = MODELS / "Data.mo"
    if not params.is_file():
        raise FileNotFoundError(f"Run derive_parameters.py first ({params})")
    base = [MODELS / "package.mo", MODELS / "Data.mo"]
    if model is None or any(
        tag in model for tag in ("CDLStandalone", "ModelicaOnly", "LittleHouseEdgeStandalone")
    ):
        stages = [MODELS / name for name in STAGE_FILES]
        extras = (
            THERMOSTAT,
            MODELS / "Stage05_CDLStandalone.mo",
        )
        return tuple(base + stages + list(extras))
    for name in STAGE_FILES:
        base.append(MODELS / name)
        if name[:-3] in model:
            break
    return tuple(base)


def simulate(
    model: str,
    *,
    stop: float,
    intervals: int,
    start: float = 0.0,
    work_name: str | None = None,
    parameters: dict[str, float] | None = None,
) -> list[dict[str, str]]:
    omc = find_omc()
    work = BUILD / (work_name or model.replace(".", "_"))
    work.mkdir(parents=True, exist_ok=True)
    prefix = model.split(".")[-1]
    result = work / f"LittleHouse.{prefix}_res.csv"
    alt = work / f"{model}_res.csv"
    result.unlink(missing_ok=True)
    loads = "".join(f'loadFile("{p.as_posix()}");\ngetErrorString();\n' for p in model_sources(model))
    param_lines = ""
    if parameters:
        param_lines = "".join(
            f'setParameterValue({model}, "{key}", {value});\ngetErrorString();\n'
            for key, value in parameters.items()
        )
    script = f"""loadModel(Buildings, {{"13.0.1"}});
getErrorString();
{loads}{param_lines}simulate({model}, startTime={start}, stopTime={stop},
  numberOfIntervals={intervals}, outputFormat="csv", tolerance=1e-6);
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