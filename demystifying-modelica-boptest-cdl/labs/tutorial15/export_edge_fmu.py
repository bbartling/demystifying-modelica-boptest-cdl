"""Export LittleHouse.Stage06_EdgeFMU as FMI 2.0 co-simulation FMU (gitignored build binary)."""
from __future__ import annotations

import subprocess
from pathlib import Path

from omc_util import BUILD, model_sources
from openmodelica_paths import find_omc

FMU_NAME = "Stage06_EdgeFMU.fmu"
MODEL = "LittleHouse.Stage06_EdgeFMU"


def edge_fmu_path() -> Path:
    return BUILD / FMU_NAME


def export_edge_fmu(*, force: bool = False) -> Path:
    out = edge_fmu_path()
    stamp = BUILD / ".edge_fmu_stamp"
    data_mo = Path(__file__).resolve().parent / "LittleHouse" / "Data.mo"
    if not force and out.is_file() and stamp.is_file():
        try:
            if stamp.read_text(encoding="utf-8").strip() == str(int(data_mo.stat().st_mtime)):
                return out
        except OSError:
            pass
    BUILD.mkdir(parents=True, exist_ok=True)
    loads = "".join(f'loadFile("{p.as_posix()}");\ngetErrorString();\n' for p in model_sources(MODEL))
    script = (
        'loadModel(Buildings, {"13.0.1"});\ngetErrorString();\ngetVersion(Buildings);\n'
        + loads
        + f'buildModelFMU({MODEL}, version="2.0", fmuType="cs", fileNamePrefix="Stage06_EdgeFMU");\n'
        "getErrorString();\n"
    )
    mos = BUILD / "export_edge_fmu.mos"
    mos.write_text(script, encoding="utf-8", newline="\n")
    out.unlink(missing_ok=True)
    proc = subprocess.run(
        [find_omc(), mos.name],
        cwd=BUILD,
        capture_output=True,
        text=True,
        errors="replace",
    )
    log = (proc.stdout or "") + "\n" + (proc.stderr or "")
    (BUILD / "export_edge_fmu.log").write_text(log, encoding="utf-8", newline="\n")
    if '"13.0.1"' not in log or proc.returncode != 0 or not out.is_file():
        raise RuntimeError(f"Stage06_EdgeFMU export failed; see {BUILD / 'export_edge_fmu.log'}")
    stamp.write_text(f"{int(data_mo.stat().st_mtime)}\n", encoding="utf-8")
    return out


if __name__ == "__main__":
    path = export_edge_fmu(force="--force" in __import__("sys").argv)
    print(f"PASS: wrote {path} ({path.stat().st_size} bytes)")