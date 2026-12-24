"""The little house of Lesson 0, as calibrated there, and the small changes that let it run one minute at a time.

The building text comes from labs/tutorial00/make_idf.py. Nothing is copied by hand, so the live twin and the
365-day Guideline 14 result describe the same model. data/guideline14.json holds the SHA-256 of the calibrated file.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import sys
import tempfile
from functools import lru_cache
from pathlib import Path

LAB = Path(__file__).resolve().parents[1]
LABS = LAB.parent
CALIBRATION = LAB / "data" / "guideline14.json"
sys.path.insert(0, str(LABS / "tutorial00"))
from make_idf import HOUSE, write_idf  # noqa: E402

MODEL_YEAR = 2026  # any year without a leap day; the weather file is a typical year
MAX_DAYS = 32
STEPS_PER_HOUR = 60
RUN_CONTROL_CHANGES = [
    "Timestep: 4 -> 60 per hour (one-minute steps)",
    "RunPeriod: full year -> the requested start date",
    "Output requests: not needed, values are read through the EnergyPlus Python API",
]


def energyplus_dir() -> Path:
    return Path(os.environ.get("ENERGYPLUS_DIR", "/opt/energyplus"))


def weather_file(root: Path | None = None) -> Path:
    return (root or energyplus_dir()) / "WeatherData" / HOUSE["weather_file"]


def location(epw: Path) -> tuple[float, float, float, float]:
    """Latitude, longitude, time zone and elevation from the weather file."""
    with epw.open(encoding="utf-8", errors="replace") as handle:
        fields = handle.readline().split(",")
    if fields[0] != "LOCATION":
        raise RuntimeError(f"{epw} has no LOCATION header")
    return float(fields[6]), float(fields[7]), float(fields[8]), float(fields[9])


@lru_cache(maxsize=1)
def calibration() -> dict:
    return json.loads(CALIBRATION.read_text(encoding="utf-8"))


def calibrated_idf(epw: Path, version: str = "26.1", inputs: dict | None = None) -> str:
    """The IDF of the winning Lesson 0 model, byte for byte."""
    inputs = inputs or calibration()["model"]["inputs"]
    with tempfile.TemporaryDirectory() as tmp:
        path = write_idf(Path(tmp) / "house.idf", inputs["infiltration_ach"], inputs["lighting_w_per_m2"], version, *location(epw))
        return path.read_text(encoding="utf-8")


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _replace_once(text: str, pattern: str, new: str) -> str:
    out, n = re.subn(pattern, new, text, flags=re.S)
    if n != 1:
        raise RuntimeError(f"expected one match for {pattern!r}, found {n}")
    return out


def one_minute(idf: str) -> str:
    """Same building and equipment, 60 steps per hour."""
    return _replace_once(idf, r"Timestep,4;", f"Timestep,{STEPS_PER_HOUR};")


def live_idf(idf: str, start: dt.date, days: int = MAX_DAYS) -> str:
    """One-minute model for a run that starts on the given day. Only run control changes, never the building."""
    end = start + dt.timedelta(days=days - 1)
    period = (f"RunPeriod,\n  Live, {start.month}, {start.day}, {start.year}, {end.month}, {end.day}, {end.year}, , "
              "Yes, Yes, No, Yes, Yes;")
    text = _replace_once(one_minute(idf), r"RunPeriod,\s*Annual,[^;]*;", period)
    return re.sub(r"Output:(Meter|Variable),[^;]*;\n", "", text)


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
