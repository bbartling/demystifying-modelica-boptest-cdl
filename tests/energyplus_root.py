"""The one EnergyPlus of all tests, for the guards and for the service alike. Imported by isolated_twin before anything else.

ENERGYPLUS_DIR names it. Without that name the usual folders are tried. What was found is written back to ENERGYPLUS_DIR, so that a service that a
test starts can not look in another place than the guard of that test. A name that leads nowhere is an error, not a reason to skip.
With TWIN_TESTS_REQUIRE=energyplus,converters (as in CI) a part that is missing is an error too.
"""
from __future__ import annotations

import os
from pathlib import Path

EXE = "energyplus.exe" if os.name == "nt" else "energyplus"
USUAL = (r"C:\EnergyPlusV26-1-0", "/opt/energyplus", "/usr/local/EnergyPlus-26-1-0", "/Applications/EnergyPlus-26-1-0")
PARTS = {"base": ("Energy+.schema.epJSON", "WeatherData"),  # the image of the twin has these and the library, but no program
         "energyplus": ("Energy+.schema.epJSON", "WeatherData", EXE), "converters": ("PreProcess/IDFVersionUpdater",)}


def missing(root: Path, part: str = "energyplus") -> list[str]:
    return [name for name in PARTS[part] if not (root / name).exists()]


def resolve(environ=os.environ, usual=USUAL) -> Path:
    named = environ.get("ENERGYPLUS_DIR")
    root = Path(named) if named else next((Path(p) for p in usual if not missing(Path(p), "base")), None)
    if named and (lacks := missing(root, "base")):
        raise RuntimeError(f"ENERGYPLUS_DIR is {named}, but {', '.join(lacks)} is not there. Correct it, or unset it to skip the tests that need EnergyPlus")
    for part in filter(None, environ.get("TWIN_TESTS_REQUIRE", "").split(",")):
        if root is None or missing(root, part):
            raise RuntimeError(f"TWIN_TESTS_REQUIRE asks for {part}, and it is not installed")
    if root is None:
        return Path("no-energyplus")
    environ["ENERGYPLUS_DIR"] = str(root)
    return root


ROOT = resolve()
HAS_EP = not missing(ROOT)
