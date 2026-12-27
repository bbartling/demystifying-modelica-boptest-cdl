"""Run the bundled house with local EnergyPlus and fit calendar-month electricity bills."""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import re
import subprocess
import tempfile
from pathlib import Path

from calibration_fit import fit, read_bills

HOUSE = Path(__file__).resolve().parents[2] / "model" / "house.idf"
PARAMETERS = {"ach": (0.8, 0.1, 1.5), "lights_w_m2": (12.0, 2.0, 16.0), "plugs_w_m2": (6.0, 1.0, 15.0)}
HOUSE_DEFAULTS = {"ach": 0.38947429656982435, "lights_w_m2": 8.049944877624512, "plugs_w_m2": 6.0}


def set_field(text, kind, name, index, value):
    pattern = re.compile(r"(?im)^\s*" + re.escape(kind) + r"\s*,\s*" + re.escape(name) + r"\s*,[^;]*;")
    matches = list(pattern.finditer(text))
    if len(matches) != 1:
        raise ValueError(f"expected one {kind} named {name}")
    match = matches[0]
    fields = match.group().split(",")
    if len(fields) <= index:
        raise ValueError(f"missing field {index} in {name}")
    fields[index] = " " + str(value)
    return text[:match.start()] + ",".join(fields) + text[match.end():]


def monthly_keys(bills):
    keys = {}
    for b in bills:
        a, end = dt.date.fromisoformat(b.start), dt.date.fromisoformat(b.end)
        next_month = dt.date(a.year + (a.month == 12), a.month % 12 + 1, 1)
        if b.fuel != "electricity" or a.day != 1 or end != next_month:
            raise ValueError("house example requires calendar-month electricity intervals")
        if a.month in keys:
            raise ValueError("house example supports one calendar year")
        keys[a.month] = b.key
    years = {dt.date.fromisoformat(b.start).year for b in bills}
    if len(years) != 1:
        raise ValueError("house example supports one calendar year")
    return keys


def read_monthly(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        columns = [c for c in reader.fieldnames or [] if "electricity:facility" in c.lower() and "[j]" in c.lower()]
        if len(columns) != 1 or "Date/Time" not in (reader.fieldnames or []):
            raise ValueError("missing monthly Electricity:Facility [J] or Date/Time column")
        result = {}
        for row in reader:
            if not row[columns[0]].strip():
                continue  # other meter frequencies can share this CSV
            match = re.match(r"\s*(\d{1,2})/", row["Date/Time"])
            if not match:
                raise ValueError("invalid EnergyPlus timestamp")
            month = int(match.group(1))
            if month not in range(1, 13) or month in result:
                raise ValueError("duplicate or invalid EnergyPlus month")
            result[month] = float(row[columns[0]]) / 3_600_000
        if set(result) != set(range(1, 13)):
            raise ValueError("expected 12 monthly meter readings")
        return result


def house_simulator(exe, weather, bills):
    keys = monthly_keys(bills)
    original = HOUSE.read_text(encoding="utf-8")
    meter = "Output:Meter, Electricity:Facility, Hourly;"
    if original.count(meter) != 1:
        raise ValueError("house IDF facility meter definition changed")
    original = original.replace(meter, "Output:Meter, Electricity:Facility, Monthly;")

    def simulate(params):
        p = dict(HOUSE_DEFAULTS)
        if set(params) - set(p):
            raise ValueError("unknown house parameter")
        p.update(params)
        text = set_field(original, "ZoneInfiltration:DesignFlowRate", "Infiltration", 8, p["ach"])
        text = set_field(text, "Lights", "OfficeLights", 6, p["lights_w_m2"])
        text = set_field(text, "ElectricEquipment", "OfficeEquipment", 6, p["plugs_w_m2"])
        # A workspace-local directory is also visible to the EnergyPlus subprocess
        # on Windows hosts that virtualize the system temporary directory.
        with tempfile.TemporaryDirectory(prefix="house-calibration-", dir=Path.cwd()) as folder:
            work = Path(folder)
            idf = work / "house.idf"
            idf.write_text(text, encoding="utf-8")
            subprocess.run([str(exe), "-w", str(weather), "-d", str(work), "-r", str(idf)],
                           check=True, stdout=subprocess.DEVNULL)
            values = read_monthly(work / "eplusmtr.csv")
        return {key: values[month] for month, key in keys.items()}
    return simulate


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bills", type=Path)
    parser.add_argument("--energyplus", type=Path, required=True, help="EnergyPlus executable matching house.idf version")
    parser.add_argument("--weather", type=Path, required=True, help="local EPW matching the house location")
    parser.add_argument("--parameter", action="append", choices=PARAMETERS, help="repeat to select parameters")
    parser.add_argument("--prior-weight", type=float, default=0.0)
    parser.add_argument("--max-evaluations", type=int, default=200)
    args = parser.parse_args()
    bills = read_bills(args.bills)
    params = {name: PARAMETERS[name] for name in (args.parameter or ["ach", "lights_w_m2"])}
    print(json.dumps(fit(bills, house_simulator(args.energyplus.resolve(), args.weather.resolve(), bills),
                         params, args.prior_weight, args.max_evaluations), indent=2))


if __name__ == "__main__":
    main()
