"""Record the Lesson 12 data pair with a real BOPTEST Docker service. Not needed to run the lesson.

  python record_benchmark.py --url http://127.0.0.1:5000

No building is contacted and no private data is used. Two sessions of the public benchmark
bestest_hydronic_heat_pump are run one after the other:

  field  a stand-in for a building. A BAS thermostat with a narrower band than the design runs every 5 min,
         an operator overrides it twice, and the room was held cool before the log starts.
         Sensor errors are then added. The log keeps one row per 15 min.
  twin   gets only what the log contains: the setpoint in effect at the start of each interval.
         It starts from normal operation, because the log does not say how warm the floor was.

Both come from the same plant model, so agreement tests the comparison method and not the model.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
for folder in ("tutorial02", "tutorial03", "tutorial09"):
    sys.path.insert(0, str(HERE.parent / folder))
from boptest_client import EXPECTED_VERSION, BoptestClient, BoptestError  # noqa: E402
from cdl_thermostat import HeatingThermostat  # noqa: E402

DATA = HERE / "data"
TESTCASE = "bestest_hydronic_heat_pump"
START_S, WARMUP_S = 20 * 86400.0, 4 * 86400.0
PRE_H, HOURS, STEP_S, SCAN_S = 12, 96, 900, 300
HEAT_C, COOL_C, SETBACK_C = 21.0, 24.0, 16.0
OVERRIDES = [(30.0, 34.0, 22.0), (75.0, 78.0, 19.0)]       # start h, end h, setpoint
TRUTH = {  # what was done to the synthetic log; compare.py never reads this
    "bas_band_k": 0.3, "bas_scan_s": SCAN_S, "pre_log_setpoint_c": 18.0,
    "zone_sensor_offset_k": -0.15, "heat_meter_gain": 0.96, "noise_seed": 20261222,
    "noise_sd": {"zone_c": 0.03, "outdoor_c": 0.1, "supply_c": 0.05, "return_c": 0.05, "flow_kg_s": 0.002,
                 "heat_w": 40.0, "power_w": 15.0},
}
POINTS = {"zone_c": "reaTZon_y", "outdoor_c": "weaSta_reaWeaTDryBul_y", "supply_c": "reaTSup_y",
          "return_c": "reaTRet_y", "heat_w": "reaQHeaPumCon_y", "floor_heat_w": "reaQFloHea_y",
          "power_w": "reaPHeaPum_y", "pump_w": "reaPPumEmi_y", "speed": "oveHeaPumY_u"}
CP = 4184.0                                                # J/(kg K), water
DIGITS = {"zone_c": 2, "outdoor_c": 1, "supply_c": 2, "return_c": 2, "flow_kg_s": 3, "heat_w": 0,
          "floor_heat_w": 0, "power_w": 0, "pump_w": 1, "compressor_pct": 0}


def set_c(value: float) -> dict:
    return {"oveTSet_u": round(value + 273.15, 2), "oveTSet_activate": 1}


def series(client: BoptestClient, t0: float, t1: float) -> dict:
    """Interval means of every point, except the zone temperature, which is the value at the interval start."""
    raw = client.results(list(POINTS.values()), t0, t1)
    time, n = np.asarray(raw["time"], float), int(round((t1 - t0) / STEP_S))
    fine = t0 + np.arange(n * 30) * STEP_S / 30 + STEP_S / 60
    out = {}
    for name, point in POINTS.items():
        values = np.asarray(raw[point], float) - (273.15 if name.endswith("_c") else 0.0)
        if name == "zone_c":
            out[name] = np.interp(t0 + np.arange(n) * STEP_S, time, values)
        else:
            out[name] = np.interp(fine, time, values).reshape(n, 30).mean(axis=1)
    out["compressor_pct"] = out.pop("speed") * 100
    # The benchmark has no flow point. Its pump runs at one speed, so flow follows from the steady heat balance.
    dt, full = out["supply_c"] - out["return_c"], out["pump_w"] > 0.99 * out["pump_w"].max()
    steady = full & np.roll(full, 1) & np.roll(full, -1) & (dt > 1)
    rated = float(np.median(out["heat_w"][steady] / (CP * dt[steady])))
    out["flow_kg_s"] = rated * out["pump_w"] / out["pump_w"].max()
    return out


def field(url: str) -> tuple[dict, dict]:
    client, stat = BoptestClient(url), HeatingThermostat(TRUTH["bas_band_k"])
    sample = client.start(TESTCASE, step_s=SCAN_S, start_time=START_S, warmup_s=WARMUP_S)
    try:
        for _ in range(PRE_H * 3600 // SCAN_S):
            sample = client.advance(set_c(TRUTH["pre_log_setpoint_c"]))
        t0, log = float(sample["time"]), {"bas_heat_call": [], "override": [], "setpoint_c": []}
        for i in range(HOURS * 3600 // SCAN_S):
            hour = i * SCAN_S / 3600
            zone = float(sample["reaTZon_y"]) - 273.15 + TRUTH["zone_sensor_offset_k"]
            call, _ = stat.step(HEAT_C, COOL_C, zone)
            held = [sp for a, b, sp in OVERRIDES if a <= hour < b]
            target = held[0] if held else (HEAT_C if call else SETBACK_C)
            if i % (STEP_S // SCAN_S) == 0:
                for key, value in zip(log, (int(call), int(bool(held)), target)):
                    log[key].append(value)
            sample = client.advance(set_c(target))
        return log, series(client, t0, float(sample["time"]))
    finally:
        client.stop(quiet=True)


def twin(url: str, setpoints: list[float]) -> dict:
    client = BoptestClient(url)
    sample = client.start(TESTCASE, step_s=STEP_S, start_time=START_S + PRE_H * 3600, warmup_s=WARMUP_S)
    try:
        t0 = float(sample["time"])
        for value in setpoints:
            sample = client.advance(set_c(value))
        return series(client, t0, float(sample["time"]))
    finally:
        client.stop(quiet=True)


def add_sensor_errors(plant: dict) -> dict:
    rng, out = np.random.default_rng(TRUTH["noise_seed"]), dict(plant)
    for name, sd in TRUTH["noise_sd"].items():
        noise = rng.normal(0, sd, len(plant[name]))
        out[name] = plant[name] + (noise if name.endswith("_c") else noise * (plant[name] > 0))
    out["zone_c"] = out["zone_c"] + TRUTH["zone_sensor_offset_k"]
    out["heat_w"] = out["heat_w"] * TRUTH["heat_meter_gain"]
    return out


def write(path: Path, columns: dict) -> None:
    n = len(next(iter(columns.values())))
    with path.open("w", newline="", encoding="utf-8") as fh:
        out = csv.writer(fh, lineterminator="\n")
        out.writerow(["t_h", *columns])
        for i in range(n):
            out.writerow([f"{i * STEP_S / 3600:g}"] + [f"{columns[c][i]:.{DIGITS.get(c, 0)}f}" for c in columns])


def control_reference() -> None:
    """Run the compiled CDL FMU on the logged inputs, so the lesson also works where no FMU can be built."""
    from replay import FIELD, FMU_CALLS, fmu_calls, load, sha256
    calls, guid = fmu_calls(load(FIELD))
    write(FMU_CALLS, {"heating": [int(h) for h, _ in calls], "cooling": [int(c) for _, c in calls]})
    print("PASS: compiled FMU replay recorded, guid", guid)
    manifest = json.loads((DATA / "manifest.json").read_text(encoding="utf-8"))
    control = manifest["control"]
    control.update(fmu_guid=guid, fmu_source_sha256=sha256(HERE.parents[1] / control["sequence"]), fmu_log_sha256=sha256(FIELD))
    (DATA / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", default=os.environ.get("BOPTEST_URL", "http://127.0.0.1:5000"))
    ap.add_argument("--fmu-only", action="store_true", help="only repeat the FMU control replay")
    args = ap.parse_args()
    if not args.fmu_only:
        version = BoptestClient(args.url).version()
        if version != EXPECTED_VERSION:
            raise BoptestError(f"BOPTEST {version}, expected {EXPECTED_VERSION}")
        log, plant = field(args.url)
        record = add_sensor_errors(plant)
        keep = ("zone_c", "outdoor_c", "supply_c", "return_c", "flow_kg_s", "heat_w", "power_w", "pump_w", "compressor_pct")
        write(DATA / "field_log.csv", {**log, **{k: record[k] for k in keep}})
        replayed = twin(args.url, log["setpoint_c"])
        write(DATA / "twin_replay.csv", {k: replayed[k] for k in (*keep, "floor_heat_w")})
        (DATA / "synthetic_truth.json").write_text(json.dumps(TRUTH, indent=2) + "\n", encoding="utf-8")
        print("PASS: two BOPTEST", version, "sessions recorded")
    control_reference()
    return 0


if __name__ == "__main__":
    sys.exit(main())
