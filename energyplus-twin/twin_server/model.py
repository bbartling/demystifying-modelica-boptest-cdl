"""The one bundled model, model/house.idf, and the run control changes that let it run one minute at a time.

There is exactly one bundled IDF, and the server never writes it; user edits are revisions in model_store.py. It is the calibrated house of Lesson 0, written by twin_server/guideline14.py, and
data/guideline14.json holds its SHA-256 and its 365-day score. Setpoints, control logic and new clients never need
another IDF: they go through the API. A run gets a temporary copy with a new time step and start date only.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
from functools import lru_cache
from pathlib import Path

from .idf import Model

LAB = Path(__file__).resolve().parents[1]
REPO_ROOT = LAB.parent
COURSE_LABS = REPO_ROOT / "demystifying-modelica-boptest-cdl" / "labs"
IDF = LAB / "model" / "house.idf"  # the only one
CALIBRATION = LAB / "data" / "guideline14.json"

MODEL_YEAR = 2026  # any year without a leap day; the weather file is a typical year
MAX_DAYS = 32
STEPS_PER_HOUR = 60
RUN_CONTROL_CHANGES = [
    "Timestep: 60 per hour (one-minute steps)",
    "RunPeriod: full year -> the requested start date",
    "Output requests: not needed, values are read through the EnergyPlus Python API",
]


def energyplus_dir() -> Path:
    return Path(os.environ.get("ENERGYPLUS_DIR", "/opt/energyplus"))


def weather_file(root: Path | None = None) -> Path:
    return (root or energyplus_dir()) / "WeatherData" / calibration()["model"]["weather_file"]


def location(epw: Path | bytes) -> tuple[float, float, float, float]:
    """Latitude, longitude, time zone and elevation from the weather file."""
    if isinstance(epw, bytes):
        fields = epw.split(b"\n", 1)[0].decode("utf-8", errors="replace").split(",")
    else:
        with epw.open(encoding="utf-8", errors="replace") as handle:
            fields = handle.readline().split(",")
    if fields[0] != "LOCATION" or len(fields) < 10:
        raise RuntimeError(f"{'the weather file' if isinstance(epw, bytes) else epw} has no LOCATION header")
    return float(fields[6]), float(fields[7]), float(fields[8]), float(fields[9])


@lru_cache(maxsize=1)
def calibration() -> dict:
    return json.loads(CALIBRATION.read_text(encoding="utf-8"))


def calibrated_idf() -> str:
    """The Guideline-14-scored IDF (strict SHA check)."""
    from .model_store import ModelStore
    from .model_workspace import store_path

    expected = calibration()["model"]["idf_sha256"]
    if IDF.is_file():
        text = IDF.read_text(encoding="utf-8")
        if sha256(text) == expected:
            return text
    # A source checkout may hold a hand-edited file; the store then still has the scored text.
    if store_path().is_file():
        try:
            return ModelStore(store_path()).content(expected)
        except KeyError:
            pass
    raise RuntimeError("The scored Guideline 14 IDF is missing or has a different SHA-256")


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def one_minute(idf: str, steps: int = STEPS_PER_HOUR) -> str:
    """Same building and equipment, 60 steps per hour, or as many as asked for."""
    m = Model(idf)
    step = m.one("Timestep")
    return (m.set(step, 0, steps) if step else m.append("Timestep", [steps])).text


def live_idf(idf: str, start: dt.date, days: int = MAX_DAYS, minutes: int = 1) -> str:
    """Model with steps of one minute, or of `minutes`, for a run that starts on the given day. Only run control changes, never the building."""
    m = Model(one_minute(idf, 60 // minutes))
    if any(i.kind.casefold().startswith("hvactemplate:") for i in m.items):
        raise ValueError("the model has HVACTemplate objects; run ExpandObjects first")
    end = start + dt.timedelta(days=days - 1)
    m = m.without("RunPeriod", *{i.kind for i in m.items if i.kind.casefold().startswith("output:")})
    control = m.one("SimulationControl")
    if control is None:
        m = m.append("SimulationControl", ["No", "No", "No", "No", "Yes"])
    else:
        for index, value in ((3, "No"), (4, "Yes")):  # design days would come before the run, or replace it
            if control.get(index).casefold() != value.casefold():
                m = m.set(m.one("SimulationControl"), index, value)
    return m.append("RunPeriod", ["Live", start.month, start.day, start.year, end.month, end.day, end.year, "", "Yes", "Yes", "No", "Yes", "Yes"]).text


def parse_start(value: str | None, utc_offset_h: float, now: dt.datetime | None = None) -> dt.datetime:
    """'now', 'MM-DD' or 'MM-DDTHH:MM' as model time (local standard time of the weather file)."""
    if value in (None, "", "now"):
        here = (now or dt.datetime.now(dt.timezone.utc)).astimezone(dt.timezone(dt.timedelta(hours=utc_offset_h)))
        value = here.strftime("%m-%dT%H:%M") if (here.month, here.day) != (2, 29) else here.strftime("02-28T%H:%M")
    m = re.fullmatch(r"(\d{2})-(\d{2})(?:T(\d{2}):(\d{2}))?", str(value))
    if not m:
        raise ValueError("start_at must be 'now', 'MM-DD' or 'MM-DDTHH:MM'")
    month, day, hour, minute = (int(x or 0) for x in m.groups())
    return dt.datetime(MODEL_YEAR, month, day, hour, minute)
