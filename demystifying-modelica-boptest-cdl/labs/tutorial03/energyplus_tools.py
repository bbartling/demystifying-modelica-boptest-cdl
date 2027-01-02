"""What the co-simulation of Lessons 3 and 8 needs from an EnergyPlus install and from an IDF."""
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tutorial01"))
from paths import epw_path, find_openstudio  # noqa: E402,F401  (Lesson 1 helpers; the lessons take epw_path from here)

MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
HEAT_VAR = "Zone Air System Sensible Heating Rate"
COOL_VAR = "Zone Air System Sensible Cooling Rate"


def bundled_energyplus_dir() -> Path:
    """The EnergyPlus beside OpenStudio, because OpenStudio 3.11 writes the house of Lesson 1 for EnergyPlus 25.2. COSIM_ENERGYPLUS_DIR names another one."""
    if env := os.environ.get("COSIM_ENERGYPLUS_DIR"):
        return Path(env)
    eplus = find_openstudio().resolve().parent.parent / "EnergyPlus"
    if (eplus / "pyenergyplus").is_dir():
        return eplus
    raise FileNotFoundError(f"No EnergyPlus with pyenergyplus next to the OpenStudio CLI ({eplus}). Set COSIM_ENERGYPLUS_DIR.")


def timestep_end(hour, step, steps_per_hour):
    """Return the timestep end from EnergyPlus's 0-23 hour and 1-based step index."""
    n = max(1, steps_per_hour)
    return divmod(hour * 60 + step * 60 // n, 60)


def names_from_idf(idf):
    text = re.sub(r"!.*", "", Path(idf).read_text(encoding="utf-8", errors="replace"))
    zones, surfaces = [], []
    for raw in text.split(";"):
        f = [x.strip() for x in raw.strip().split(",")]
        kind = f[0].upper()
        if kind == "ZONE":
            zones.append(f[1])
        elif kind in ("BUILDINGSURFACE:DETAILED", "FENESTRATIONSURFACE:DETAILED"):
            surfaces.append(f[1])
    return zones, surfaces
