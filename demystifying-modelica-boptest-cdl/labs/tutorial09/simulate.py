"""Closed loop: BOPTEST bestest_hydronic_heat_pump + the Lesson 2 CDL thermostat as supervisor.

  python simulate.py                          # baseline vs CDL on the peak heating day
  python simulate.py --url https://api.boptest.net
  python simulate.py --period typical_heat_day --step 900
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from boptest_client import EXPECTED_VERSION, BoptestClient, BoptestError
from heat_pump_case import (BASELINE_SET_K, FLOOR_HEAT_W, HP_POWER_W, OUTDOOR_K, SETPOINT_U, SUPPLY_K,
                            TESTCASE, TREND_POINTS, ZONE_K, Supervisor, house_setpoints, k_to_c, sim_clock)

RESULTS = HERE / "results"
DEFAULT_URL = os.environ.get("BOPTEST_URL", "http://127.0.0.1:5000")


def run_case(url: str, mode: str, period: str = "peak_heat_day", days: float = 1.0, step_s: float = 900.0,
             setback_c: float = 16.0, on_sample=None) -> dict:
    """Run one BOPTEST session and return its rows and KPIs. mode: baseline | cdl | setback."""
    heat_sp, cool_sp = house_setpoints()
    sup = Supervisor(heat_sp, cool_sp, setback_c, mode="baseline" if mode == "baseline" else mode)
    client = BoptestClient(url)
    version = client.version()
    if version != EXPECTED_VERSION:
        print(f"WARNING: BOPTEST version {version!r}, lessons were checked on {EXPECTED_VERSION}", flush=True)
    first = client.start(TESTCASE, scenario={"time_period": period, "electricity_price": "constant"}, step_s=step_s)
    rows = []
    try:
        inputs, meas = client.inputs(), client.measurements()
        for name in (SETPOINT_U,):
            if name not in inputs:
                raise BoptestError(f"{TESTCASE} does not declare input {name}")
        for name in (ZONE_K, OUTDOOR_K):
            if name not in meas:
                raise BoptestError(f"{TESTCASE} does not declare measurement {name}")
        sample = first
        steps = int(round(days * 86400 / step_s))
        signals = sup.command(sample) if mode != "baseline" else {}
        for _ in range(steps):
            previous = float(sample["time"])
            sample = client.advance(signals)
            if abs(float(sample["time"]) - previous - step_s) > 1e-6 and rows:
                raise BoptestError(f"model time jumped from {previous} to {sample['time']}, expected step {step_s}")
            row = record(sample, sup, mode)
            rows.append(row)
            if on_sample:
                on_sample(sample, sup)
            signals = sup.command(sample) if mode != "baseline" else {}
        kpi = client.kpi()
        start = rows[0]["time_s"] - step_s
        trend = client.results(TREND_POINTS, start, rows[-1]["time_s"])
    finally:
        client.stop(quiet=True)
    return {"mode": mode, "period": period, "step_s": step_s, "version": version, "rows": rows,
            "kpi": kpi, "trend_points": sorted(trend) if isinstance(trend, dict) else []}


def record(sample: dict, sup: Supervisor, mode: str) -> dict:
    clock = sim_clock(sample["time"])
    return {
        "time_s": float(sample["time"]),
        "clock": f"{clock['month']:02d}-{clock['day']:02d} {clock['hour']:02d}:{clock['minute']:02d}",
        "mode": mode,
        "zone_C": round(k_to_c(float(sample[ZONE_K])), 3),
        "outdoor_C": round(k_to_c(float(sample[OUTDOOR_K])), 3),
        "supply_water_C": round(k_to_c(float(sample[SUPPLY_K])), 3) if sample.get(SUPPLY_K) is not None else "",
        "baseline_heat_setpoint_C": round(k_to_c(float(sample[BASELINE_SET_K])), 3) if sample.get(BASELINE_SET_K) is not None else "",
        "setpoint_overwrite_C": round(k_to_c(float(sample[SETPOINT_U])), 3) if sample.get(SETPOINT_U) is not None else "",
        "cdl_heating": int(sup.heating) if mode != "baseline" else "",
        "hp_power_W": round(float(sample[HP_POWER_W]), 1) if sample.get(HP_POWER_W) is not None else "",
        "floor_heat_W": round(float(sample[FLOOR_HEAT_W]), 1) if sample.get(FLOOR_HEAT_W) is not None else "",
    }


def write_csv(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def plot(path: Path, cases: list[dict]) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(10, 6.5), sharex=True)
    for case in cases:
        hours = [(r["time_s"] - cases[0]["rows"][0]["time_s"]) / 3600 for r in case["rows"]]
        ax1.plot(hours, [r["zone_C"] for r in case["rows"]], label=f"{case['mode']} zone")
        ax2.plot(hours, [float("nan") if r["hp_power_W"] == "" else r["hp_power_W"] / 1000 for r in case["rows"]], label=f"{case['mode']} heat pump kW")
    ax1.plot(hours, [r["outdoor_C"] for r in cases[0]["rows"]], "k--", lw=0.8, label="outdoor")
    ax1.axhline(house_setpoints()[0], color="gray", lw=0.8, ls=":", label="heating setpoint")
    ax1.set_ylabel("Temperature (degC)")
    ax2.set_ylabel("Heat pump power (kW)")
    ax2.set_xlabel(f"Hours from start of {cases[0]['period']}")
    for ax in (ax1, ax2):
        ax.grid(alpha=0.3)
        ax.legend(loc="best", fontsize=8)
    fig.suptitle(f"BOPTEST {TESTCASE}: baseline controller vs Lesson 2 CDL thermostat")
    fig.tight_layout()
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=130)
    plt.close(fig)


def summarize(case: dict) -> dict:
    zones = [r["zone_C"] for r in case["rows"]]
    kpi = case["kpi"] or {}
    return {
        "mode": case["mode"],
        "zone_min_C": min(zones),
        "zone_max_C": max(zones),
        "kpi_ener_tot": kpi.get("ener_tot"),
        "kpi_tdis_tot": kpi.get("tdis_tot"),
        "kpi_cost_tot": kpi.get("cost_tot"),
        "kpi_pele_tot": kpi.get("pele_tot"),
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", default=DEFAULT_URL)
    ap.add_argument("--period", default="peak_heat_day", help="BOPTEST scenario time_period")
    ap.add_argument("--days", type=float, default=1.0)
    ap.add_argument("--step", type=float, default=900.0, help="communication step in seconds")
    ap.add_argument("--setback", type=float, default=16.0, help="setpoint written while the CDL heating call is OFF")
    ap.add_argument("--modes", nargs="+", default=["baseline", "cdl"], choices=["baseline", "cdl", "setback"])
    ap.add_argument("--plot", action="store_true", help="also write results/boptest_cdl_vs_baseline.png")
    args = ap.parse_args(argv)

    cases = []
    for mode in args.modes:
        print(f"Lesson 9: running {mode} on {args.period} ({args.days} day, step {args.step:.0f} s) at {args.url}", flush=True)
        case = run_case(args.url, mode, args.period, args.days, args.step, args.setback)
        write_csv(RESULTS / f"{mode}_{args.period}.csv", case["rows"])
        cases.append(case)
    summary = [summarize(c) for c in cases]
    (RESULTS / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    for s in summary:
        print(json.dumps(s))
    if args.plot:
        plot(RESULTS / "boptest_cdl_vs_baseline.png", cases)
    print(f"PASS: Lesson 9 BOPTEST runs complete ({', '.join(args.modes)}); results in {RESULTS}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
