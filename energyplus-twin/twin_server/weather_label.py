"""Turn EPW LOCATION fields into a short place name for UI labels."""
from __future__ import annotations

import re

from . import model


def friendly_weather_location(city: str, state: str = "", country: str = "") -> str:
    """e.g. Chicago Ohare Intl Ap + IL + USA -> Chicago O'Hare, IL"""
    c = city.strip()
    if not c:
        return "Chicago O'Hare, IL"
    c = re.sub(r"\bOhare\b", "O'Hare", c, flags=re.I)
    c = re.sub(r"\s+Intl\.?\s*Ap\.?", "", c, flags=re.I)
    c = re.sub(r"\s+International\s+Airport", "", c, flags=re.I)
    c = re.sub(r"\s+", " ", c).strip()
    st = state.strip()
    if st.upper() in ("USA", "US", country.strip().upper()) and not st:
        st = ""
    if st and st.upper() not in ("USA", "US"):
        return f"{c}, {st}"
    return c


def from_epw_header(line: str) -> str:
    fields = line.split(",")
    if fields[0] != "LOCATION" or len(fields) < 3:
        return "Chicago O'Hare, IL"
    country = fields[3] if len(fields) > 3 else ""
    return friendly_weather_location(fields[1], fields[2], country)


def summary(published: bytes | None) -> dict[str, str]:
    """The weather of the active model in a few words. None: the file of the bundled house."""
    if published is None:
        try:
            with model.weather_file().open(encoding="utf-8", errors="replace") as file:
                header = file.readline()
        except (OSError, RuntimeError, ValueError):
            header = ""
        return {"file": model.calibration()["model"]["weather_file"], "location": from_epw_header(header), "kind": "TMY3 typical meteorological year",
                "source": "EnergyPlus WeatherData directory in the twin Docker image"}
    header = published.partition(b"\n")[0].decode("utf-8-sig", errors="replace").strip()
    fields = header.split(",")
    known = len(fields) >= 9 and fields[0] == "LOCATION" and bool(fields[1].strip())
    return {"file": "published.epw", "location": from_epw_header(header) if known else "Unknown EPW station", "kind": known and fields[4].strip() or "EPW", "source": "Published model revision"}
