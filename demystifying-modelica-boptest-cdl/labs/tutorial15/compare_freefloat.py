"""Three-day January free float: canonical EnergyPlus vs MixedAir Modelica (ZONE ONE)."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
LABS = ROOT.parent
RESULTS = ROOT / "results"

FREEFLOAT_RMSE_LIMIT_C = 5.0


def _documented_initial_zone_c() -> float:
    house = json.loads((LABS / "house.json").read_text(encoding="utf-8"))
    return float(house.get("freefloat_initial_zone_c", 20.0))


def run_energyplus_freefloat() -> pd.DataFrame:
    from ep_zone import zone_mean_air_column  # noqa: WPS433
    from house_idf import write_freefloat_idf  # noqa: WPS433

    sys.path.insert(0, str(LABS / "tutorial00"))
    from run_energyplus import find_install, find_weather  # noqa: WPS433

    eplus, exe = find_install()
    idf = write_freefloat_idf(days=3)
    out = RESULTS / "ep_freefloat"
    out.mkdir(parents=True, exist_ok=True)
    epw = find_weather(eplus)
    proc = subprocess.run(
        [str(exe), "-w", str(epw), "-d", str(out), "-r", str(idf)],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    err = (proc.stderr or "").strip()
    if err and "Fatal" in err:
        raise RuntimeError(f"EnergyPlus free-float failed: {err}")
    csv_path = out / "eplusout.csv"
    if not csv_path.is_file():
        raise RuntimeError(f"EnergyPlus did not write {csv_path}")
    frame = pd.read_csv(csv_path, encoding="utf-8")
    col = zone_mean_air_column(list(frame.columns))
    from ep_csv_time import hour_ending_elapsed_seconds  # noqa: WPS433

    elapsed = hour_ending_elapsed_seconds(frame["Date/Time"])
    ok = elapsed.notna()
    if not ok.any():
        raise RuntimeError("Could not parse EnergyPlus Date/Time stamps for alignment")
    temps = pd.to_numeric(frame.loc[ok, col], errors="coerce").reset_index(drop=True)
    return pd.DataFrame(
        {
            "time_s": elapsed[ok].reset_index(drop=True),
            "T_C": temps,
        }
    )


def run_modelica_freefloat(*, zone_start_k: float) -> pd.DataFrame:
    from derive_parameters import main as write_params  # noqa: WPS433
    from omc_util import simulate  # noqa: WPS433

    write_params(freefloat_initial_k=zone_start_k)
    rows = simulate(
        "LittleHouse.Stage06_DetailedFreeFloat",
        stop=259200,
        intervals=72,
    )
    tkey = next(c for c in rows[0] if c == "time" or c.endswith(".time"))
    ykey = next(c for c in rows[0] if c.endswith("TRoomSensor"))
    return pd.DataFrame(
        {
            "time_s": [float(r[tkey]) for r in rows],
            "T_C": [float(r[ykey]) - 273.15 for r in rows],
        }
    )


def align_and_score(ep: pd.DataFrame, mo: pd.DataFrame) -> dict:
    merged = pd.merge_asof(
        ep.sort_values("time_s"),
        mo.sort_values("time_s"),
        on="time_s",
        direction="nearest",
        tolerance=1800,
        suffixes=("_ep", "_mo"),
    ).dropna()
    if merged.empty:
        raise RuntimeError("No overlapping timestamps between EnergyPlus and Modelica free-float runs")
    err = merged["T_C_mo"] - merged["T_C_ep"]
    return {
        "label": "3-day January free float (canonical one-zone house, HVAC and internal gains off)",
        "zone": "ZONE ONE",
        "initial_zone_c_documented": _documented_initial_zone_c(),
        "ep_first_hour_end_c": float(ep["T_C"].iloc[0]),
        "modelica_t0_c": float(mo.loc[mo["time_s"] <= 1.0, "T_C"].iloc[-1]),
        "hours_aligned": int(len(merged)),
        "modelica_model": "LittleHouse.Stage06_DetailedFreeFloat",
        "temperature_bias_c": float(err.mean()),
        "temperature_rmse_c": float(np.sqrt(np.mean(err**2))),
        "rmse_limit_c": FREEFLOAT_RMSE_LIMIT_C,
        "passes_rmse_limit": float(np.sqrt(np.mean(err**2))) <= FREEFLOAT_RMSE_LIMIT_C,
    }


def main() -> dict:
    from derive_parameters import main as write_params  # noqa: WPS433

    RESULTS.mkdir(parents=True, exist_ok=True)
    initial_c = _documented_initial_zone_c()
    ep = run_energyplus_freefloat()
    mo = run_modelica_freefloat(zone_start_k=initial_c + 273.15)
    ep.to_csv(RESULTS / "freefloat_ep_hourly.csv", index=False, encoding="utf-8")
    mo.to_csv(RESULTS / "freefloat_modelica.csv", index=False, encoding="utf-8")
    report = align_and_score(ep, mo)
    (RESULTS / "freefloat_compare.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    write_params()  # restore house.json default freefloatInitial_K for later lesson steps
    print(
        f"Free float RMSE={report['temperature_rmse_c']:.2f} C "
        f"(limit {FREEFLOAT_RMSE_LIMIT_C} C, {report['hours_aligned']} aligned samples)"
    )
    if not report["passes_rmse_limit"]:
        raise SystemExit(f"FAIL: free-float RMSE exceeds {FREEFLOAT_RMSE_LIMIT_C} C")
    return report


if __name__ == "__main__":
    main()