"""Compile the CDL thermostat into an FMU for the simulated year. HeatingThermostat.mo is the source, the same file that translate_cdl.py turns into JavaScript.

    HeatingThermostat.mo  --OpenModelica-->  FMU with C sources  --this script-->  heating_thermostat.fmu for Windows and Linux

    python build_fmu.py     needs OpenModelica with Buildings 13.0.1 (labs/tutorial02) on Windows, and Docker for the Linux binary

The result is committed, because the server needs no compiler then. provenance.json inside it names the source by its hash, and a test fails
when HeatingThermostat.mo changes without a new FMU.
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

import translate_cdl

HERE = Path(__file__).resolve().parent
TARGET = HERE / "heating_thermostat.fmu"
IMAGE = "python:3.12-slim"  # the base of the server image, so the C library is the same
NAME = "HeatingThermostat"
COMPILE = f"""set -e
exec 3>&1 1>&2
apt-get update -qq; apt-get install -y -qq --no-install-recommends gcc libc6-dev make cmake binutils
cp -r /w/fmu /b; mkdir /b/sources/build; cd /b/sources/build
cmake .. -DRUNTIME_DEPENDENCIES_LEVEL=none; make -j4
strip {NAME}.so; cat {NAME}.so >&3"""  # the binary is the only thing on the standard output


def without_user(data: bytes) -> bytes:
    """OpenModelica writes the paths of this computer into the binary. Their user folder gets as many dots, so that nothing in the file moves."""
    for home in (Path.home().as_posix(), str(Path.home()), str(Path.home()).replace("\\", "\\\\")):
        data = data.replace(home.encode(), b"." * len(home.encode()))
    return data


def main() -> None:
    sys.path.insert(0, str(translate_cdl.SOURCE.parents[1]))
    import export_fmu

    made = export_fmu.export_fmu()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        work = Path(tmp)
        with zipfile.ZipFile(made) as z:
            z.extractall(work / "fmu")
        done = subprocess.run(["docker", "run", "--rm", "-v", f"{work}:/w:ro", IMAGE, "sh", "-c", COMPILE], capture_output=True)
        if done.returncode or not done.stdout.startswith(b"\x7fELF"):
            raise SystemExit(f"FAIL: no Linux binary\n{done.stderr.decode(errors='replace')[-3000:]}")
        kept = [work / "fmu" / "modelDescription.xml", *(work / "fmu" / "binaries" / "win64").glob("*.dll"), *(p for p in (work / "fmu" / "resources").rglob("*") if p.is_file())]
        parts = {p.relative_to(work / "fmu").as_posix(): p.read_bytes() for p in kept}
    parts[f"binaries/linux64/{NAME}.so"] = done.stdout
    parts["provenance.json"] = json.dumps({"source": translate_cdl.SOURCE.name, "source_sha256": translate_cdl.fingerprint(), "tool": "OpenModelica", "buildings": "13.0.1",
                                           "platforms": ["win64", "linux64"]}, indent=1).encode()
    with zipfile.ZipFile(TARGET, "w") as z:
        for name, data in sorted(parts.items()):
            z.writestr(zipfile.ZipInfo(name, (2027, 1, 1, 0, 0, 0)), without_user(data), zipfile.ZIP_DEFLATED)
    print(f"wrote {TARGET.name} ({TARGET.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
