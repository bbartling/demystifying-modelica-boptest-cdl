"""Portable OpenModelica / Buildings library discovery (Linux + Windows)."""
from __future__ import annotations

import os
import shutil
from pathlib import Path


def openmodelica_library_dirs() -> list[Path]:
    dirs: list[Path] = []
    env = os.environ.get("OPENMODELICALIBRARIES")
    if env:
        dirs.append(Path(env))
    if os.name == "nt":
        appdata = os.environ.get("APPDATA", "")
        if appdata:
            dirs.append(Path(appdata) / ".openmodelica" / "libraries")
        userprofile = os.environ.get("USERPROFILE", "")
        if userprofile:
            dirs.append(Path(userprofile) / ".openmodelica" / "libraries")
    dirs.append(Path.home() / ".openmodelica" / "libraries")
    buildings_root = os.environ.get("BUILDINGS_LIBRARY_ROOT")
    if buildings_root:
        dirs.insert(0, Path(buildings_root))
    out: list[Path] = []
    seen: set[Path] = set()
    for d in dirs:
        p = d.expanduser()
        if p in seen or not p.is_dir():
            continue
        seen.add(p)
        out.append(p)
    return out


def find_buildings_library(version: str = "13.0.1") -> Path:
    name = f"Buildings {version}"
    for lib_dir in openmodelica_library_dirs():
        candidate = lib_dir / name
        if candidate.is_dir() and (candidate / "package.mo").is_file():
            return candidate
    raise FileNotFoundError(
        f"Could not find {name}. Set BUILDINGS_LIBRARY_ROOT or install via labs/tutorial02/install.mos. "
        f"Searched: {', '.join(str(p) for p in openmodelica_library_dirs())}"
    )


def chicago_weather_mos() -> Path:
    mos = (
        find_buildings_library()
        / "Resources/weatherdata/USA_IL_Chicago-OHare.Intl.AP.725300_TMY3.mos"
    )
    if not mos.is_file():
        raise FileNotFoundError(f"Missing Buildings weather file: {mos}")
    return mos


def resolve_epw_snippet(epw: Path, hours: int) -> tuple[list[list[float]], float]:
    lines = epw.read_text(encoding="utf-8", errors="replace").splitlines()
    data_start = next(i for i, line in enumerate(lines) if line.startswith("DATA PERIODS"))
    solar_sum = 0.0
    table: list[list[float]] = []
    for hour in range(hours):
        fields = lines[data_start + 1 + hour].split(",")
        tout_k = float(fields[6]) + 273.15
        beam = float(fields[13])
        diffuse = float(fields[15])
        solar_sum += max(beam + diffuse, 0.0)
        table.append([hour * 3600.0, tout_k])
    return table, solar_sum / max(hours, 1)


def find_omc() -> str:
    executable = os.environ.get("OMC_EXE") or shutil.which("omc")
    if executable and Path(executable).exists():
        return str(executable)
    if os.name == "nt":
        for candidate in (
            Path(os.environ.get("ProgramFiles", "")) / "OpenModelica" / "bin" / "omc.exe",
            Path("C:/OpenModelica/bin/omc.exe"),
        ):
            if candidate.is_file():
                return str(candidate)
    for pattern in ("/usr/bin/omc", "/usr/local/bin/omc"):
        if Path(pattern).is_file():
            return pattern
    raise FileNotFoundError("OpenModelica (omc) not found. Set OMC_EXE or install OpenModelica.")