"""Copy the Lesson 01 house IDF and add the hourly outputs the Unity viewer needs.

Writes energyplus/house_viewer.idf (full year) and energyplus/house_live.idf (Jan 1-7,
for live_stream.py). The geometry, constructions, loads and setpoints are untouched;
only Output:Variable objects (and, for the live copy, the run period) change.
"""
import re

from lesson05_paths import HOUSE_IDF, ROOT

OUTPUTS = [
    "Zone Mean Air Temperature",
    "Surface Inside Face Temperature",
    "Zone Ideal Loads Zone Sensible Heating Rate",
    "Zone Ideal Loads Zone Sensible Cooling Rate",
    # keyed by zone name (the ideal-loads rates above are keyed by the ideal-loads system name)
    "Zone Air System Sensible Heating Rate",
    "Zone Air System Sensible Cooling Rate",
    "Site Outdoor Air Drybulb Temperature",
]


def add_outputs(text):
    lines = [f"Output:Variable,*,{name},Hourly;" for name in OUTPUTS]
    if "Output:SQLite" not in text:
        lines.append("Output:SQLite,SimpleAndTabular;")
    return text.rstrip() + "\n\n! Lesson 05 viewer outputs\n" + "\n".join(lines) + "\n"


def set_run_period(text, end_month, end_day):
    """Rewrite the RunPeriod to start Jan 1 and end on end_month/end_day (other fields kept)."""
    match = re.search(r"^\s*RunPeriod,[^;]*;", text, flags=re.IGNORECASE | re.MULTILINE)
    if not match:
        raise SystemExit("Could not find the RunPeriod in the house IDF")
    body = re.sub(r"!.*", "", match.group(0)).rstrip().rstrip(";")
    fields = [f.strip() for f in body.split(",")]
    # RunPeriod, name, begin month, begin day, begin year, end month, end day, ...
    fields[2], fields[3], fields[5], fields[6] = "1", "1", str(end_month), str(end_day)
    new = "\n" + fields[0] + ",\n  " + ",\n  ".join(fields[1:]) + ";"
    return text[:match.start()] + new + text[match.end():]


def main():
    if not HOUSE_IDF.exists():
        raise SystemExit(f"{HOUSE_IDF} not found. Run labs/tutorial01/run_all.py first.")
    text = HOUSE_IDF.read_text(encoding="utf-8", errors="replace")
    out = ROOT / "energyplus"
    out.mkdir(exist_ok=True)
    annual = add_outputs(text)
    (out / "house_viewer.idf").write_text(annual, encoding="utf-8", newline="\n")
    (out / "house_live.idf").write_text(set_run_period(annual, 1, 7), encoding="utf-8", newline="\n")
    print("Wrote", out / "house_viewer.idf", "and", out / "house_live.idf")


if __name__ == "__main__":
    main()
