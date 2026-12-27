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
    "Stage06_CosimStep.mo",
    "Stage06_EdgeFMU.mo",
    "Stage06_EdgeIdle.mo",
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


COSIM_STEP_MODEL = "LittleHouse.Stage06_CosimStep"
COSIM_STEP_WORK = "cdl_cosim_step"
DEFAULT_VARIABLE_FILTER = "time|plant.TRoomSensor|plant.PeleFacility|plant.QHvac"
EDGE_SCHEDULE_FILTER = (
    "time|plant.TRoomSensor|plant.PeleFacility|plant.QHvac|uHeatEcho|uCoolEcho"
)
CALIBRATION_VARIABLE_FILTER = "time|plant.PeleFacility"


def modelica_simulation_binary(work: Path, model: str) -> Path:
    """Return the compiled Modelica executable (handles Windows .exe suffix)."""
    stem = f"LittleHouse.{model.split('.')[-1]}"
    if os.name == "nt":
        exe = work / f"{stem}.exe"
        if exe.is_file():
            return exe
    exe = work / stem
    if exe.is_file():
        return exe
    if os.name == "nt":
        alt = work / stem
        if alt.is_file():
            return alt
    raise FileNotFoundError(f"No simulation binary for {model} under {work}")


def _override_flags(model: str, parameters: dict[str, float] | None) -> str:
    if not parameters:
        return ""
    assignments = []
    for key, value in parameters.items():
        assignments.append(f"{key}={value}")
    return "-override " + ",".join(assignments)


def simulate(
    model: str,
    *,
    stop: float,
    intervals: int,
    start: float = 0.0,
    work_name: str | None = None,
    parameters: dict[str, float | bool] | None = None,
    init_mat: Path | None = None,
    init_time: float | None = None,
    output_format: str = "csv",
    variable_filter: str | None = None,
    tolerance: float = 1e-6,
    emit_protected: bool = False,
    extra_simflags: str = "",
) -> list[dict[str, str]]:
    omc = find_omc()
    work = BUILD / (work_name or model.replace(".", "_"))
    work.mkdir(parents=True, exist_ok=True)
    prefix = model.split(".")[-1]
    result = work / f"LittleHouse.{prefix}_res.csv"
    alt = work / f"{model}_res.csv"
    if init_mat is None:
        result.unlink(missing_ok=True)
    loads = "".join(f'loadFile("{p.as_posix()}");\ngetErrorString();\n' for p in model_sources(model))
    float_params = {k: float(v) for k, v in (parameters or {}).items()}
    flags = _override_flags(model, float_params or None)
    carry = ""
    if init_mat is not None:
        init_abs = init_mat.resolve()
        if not init_abs.is_file():
            raise FileNotFoundError(f"Missing Modelica init file {init_abs}")
        carry = f"-iif={init_abs.as_posix()} -iim=none"
        if init_time is not None:
            carry += f" -iit={init_time}"
    extras = "-alarm=0"
    if emit_protected:
        extras += " -emit_protected"
    if extra_simflags:
        extras += f" {extra_simflags.strip()}"
    simflags = " ".join(part for part in (flags, carry, extras) if part).strip()
    vfilter = variable_filter or (DEFAULT_VARIABLE_FILTER if output_format == "csv" else ".*")
    script = f"""loadModel(Buildings, {{"13.0.1"}});
getErrorString();
{loads}simulate({model}, startTime={start}, stopTime={stop},
  numberOfIntervals={intervals}, outputFormat="{output_format}", tolerance={tolerance},
  variableFilter="{vfilter}"{f', simflags="{simflags}"' if simflags else ""});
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
    mat_path = result_mat_file(work, model)
    ok = (
        proc.returncode == 0
        and "LOG_SUCCESS" in log
        and "Simulation execution failed" not in log
        and (result.is_file() or (output_format == "mat" and mat_path.is_file()))
    )
    if not ok:
        raise RuntimeError(f"Modelica simulate failed for {model}; see {work / 'compiler.log'}")
    if output_format == "mat" and not result.is_file():
        return []
    with result.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def result_mat_file(work: Path, model: str, *, result_prefix: str | None = None) -> Path:
    if result_prefix:
        mat = work / f"{result_prefix}_res.mat"
        if mat.is_file():
            return mat
    prefix = model.split(".")[-1]
    mat = work / f"LittleHouse.{prefix}_res.mat"
    if mat.is_file():
        return mat
    alt = work / f"{model}_res.mat"
    return alt


def cosim_step_work() -> Path:
    work = BUILD / COSIM_STEP_WORK
    work.mkdir(parents=True, exist_ok=True)
    return work


def ensure_cosim_step_built() -> Path:
    """Compile Stage06_CosimStep once; subsequent steps call the binary directly."""
    work = cosim_step_work()
    stamp = work / ".cosim_step_built"
    data_mo = MODELS / "Data.mo"
    try:
        exe = modelica_simulation_binary(work, COSIM_STEP_MODEL)
        stamp_ok = stamp.is_file() and exe.is_file()
    except FileNotFoundError:
        stamp_ok = False
        exe = None
    if stamp_ok:
        try:
            stamp_ok = stamp.read_text(encoding="utf-8").strip() == str(int(data_mo.stat().st_mtime))
        except OSError:
            stamp_ok = False
    if stamp_ok:
        return work
    simulate(
        COSIM_STEP_MODEL,
        stop=600.0,
        intervals=1,
        work_name=COSIM_STEP_WORK,
        parameters={"uHeatCmd": 0.0, "uCoolCmd": 0.0},
        output_format="mat",
        emit_protected=True,
        variable_filter=".*",
    )
    stamp.write_text(f"{int(data_mo.stat().st_mtime)}\n", encoding="utf-8")
    exe = modelica_simulation_binary(work, COSIM_STEP_MODEL)
    return work


def run_cosim_step(
    *,
    start_s: float,
    stop_s: float,
    u_heat: bool,
    u_cool: bool,
    init_mat: Path | None = None,
    init_time_s: float | None = None,
    t_air_start_k: float | None = None,
) -> Path:
    """Run one 600 s CDL window; return path to the result .mat (with protected states for -iif)."""
    work = ensure_cosim_step_built()
    exe = modelica_simulation_binary(work, COSIM_STEP_MODEL)
    prefix = f"step_{int(start_s):d}_{int(stop_s)}_{1 if u_heat else 0}{1 if u_cool else 0}"
    mat = work / f"{prefix}.mat"
    heat_lit = "true" if u_heat else "false"
    cool_lit = "true" if u_cool else "false"
    overrides = [
        f"uHeatCmd={1.0 if u_heat else 0.0}",
        f"uCoolCmd={1.0 if u_cool else 0.0}",
        f"heatConst.k={heat_lit}",
        f"coolConst.k={cool_lit}",
        f"plant.uHeat={heat_lit}",
        f"plant.uCool={cool_lit}",
    ]
    if init_mat is None and t_air_start_k is not None:
        overrides.append(f"TAir_start={t_air_start_k}")
    step = stop_s - start_s
    cmd = [
        str(exe),
        f"-startTime={start_s}",
        f"-stopTime={stop_s}",
        f"-stepSize={step}",
        "-emit_protected",
        f"-r={mat}",
        "-alarm=0",
    ]
    if init_mat is not None:
        init_abs = init_mat.resolve()
        if not init_abs.is_file():
            raise FileNotFoundError(f"Missing cosim init mat {init_abs}")
        iit = init_time_s if init_time_s is not None else start_s
        cmd.extend(["-iif", str(init_abs), "-iim", "none", "-iit", str(iit)])
    # Apply heat/cool after -iif so carry files cannot stick the first step's commands (Windows/Linux).
    cmd.extend(["-override", ",".join(overrides)])
    proc = subprocess.run(
        cmd,
        cwd=work,
        capture_output=True,
        text=True,
        errors="replace",
    )
    log = work / f"{prefix}.log"
    log.write_text((proc.stdout or "") + "\n" + (proc.stderr or ""), encoding="utf-8")
    success = proc.returncode == 0 and "LOG_SUCCESS" in (proc.stdout or "")
    if not success or not mat.is_file():
        raise RuntimeError(f"Cosim step {start_s}-{stop_s} s failed; see {log}")
    return mat