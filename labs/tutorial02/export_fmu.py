"""Export HeatingThermostat as an FMI 2.0 co-simulation FMU.

Requires OpenModelica (omc on PATH or OMC_EXE) and Buildings 13.0.1
(`omc labs/tutorial02/install.mos` once). The FMU is written to
build/HeatingThermostat.fmu and is gitignored: it is a platform binary.

    python labs/tutorial02/export_fmu.py
"""
import glob
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BUILD = ROOT / "build"
MODEL = ROOT / "models" / "HeatingThermostat.mo"
FMU_NAME = "HeatingThermostat.fmu"


def find_omc():
    executable = os.environ.get("OMC_EXE") or shutil.which("omc")
    if executable and Path(executable).exists():
        return str(executable)
    for pattern in (
        r"C:\Program Files\OpenModelica*\bin\omc.exe",
        r"C:\Program Files (x86)\OpenModelica*\bin\omc.exe",
        "/usr/local/bin/omc",
        "/usr/bin/omc",
    ):
        matches = sorted(glob.glob(pattern), reverse=True)
        if matches and Path(matches[0]).exists():
            return matches[0]
    raise FileNotFoundError("Cannot find omc. Set OMC_EXE or add omc to PATH.")


def mos_script() -> str:
    """OpenModelica script that loads Buildings and exports the CDL block.

    Inputs TSetHeat, TSetCool, TRoom (K) and Boolean outputs heating, cooling
    become FMU variables. fmuType cs is co-simulation: the runner calls doStep
    once per EnergyPlus zone timestep.
    """
    model = MODEL.resolve().as_posix()
    return (
        'loadModel(Buildings, {"13.0.1"});\n'
        "getErrorString();\n"
        # omc does not echo the loadModel argument. getVersion prints
        # "13.0.1", which export_fmu requires in the log.
        "getVersion(Buildings);\n"
        f'loadFile("{model}");\n'
        "getErrorString();\n"
        'buildModelFMU(HeatingThermostat, version="2.0", fmuType="cs", '
        'fileNamePrefix="HeatingThermostat");\n'
        "getErrorString();\n"
    )


def export_fmu(omc=None) -> Path:
    BUILD.mkdir(exist_ok=True)
    omc = omc or find_omc()
    script = BUILD / "export_fmu.mos"
    script.write_text(mos_script(), encoding="utf-8", newline="\n")
    # Drop a stale FMU so a failed export cannot be mistaken for a new one.
    fmu = BUILD / FMU_NAME
    fmu.unlink(missing_ok=True)
    process = subprocess.run(
        [omc, script.name], cwd=BUILD, capture_output=True, text=True, errors="replace",
    )
    log = process.stdout + "\n" + process.stderr
    (BUILD / "export_fmu.log").write_text(log, encoding="utf-8", newline="\n")
    if '"13.0.1"' not in log:
        print(log)
        raise SystemExit("Buildings 13.0.1 did not load; run: omc labs/tutorial02/install.mos")
    if process.returncode != 0 or not fmu.is_file():
        print(log)
        raise SystemExit(f"FMU export failed; inspect {BUILD / 'export_fmu.log'}")
    print(f"PASS: wrote {fmu} ({fmu.stat().st_size} bytes)")
    return fmu


if __name__ == "__main__":
    try:
        export_fmu()
    except FileNotFoundError as exc:
        raise SystemExit(str(exc)) from exc
