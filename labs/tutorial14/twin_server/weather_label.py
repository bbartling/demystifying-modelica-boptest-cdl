"""Turn EPW LOCATION fields into a short place name for UI labels."""
from __future__ import annotations

import re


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