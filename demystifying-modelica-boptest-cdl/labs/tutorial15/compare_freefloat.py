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
INITIAL_ZONE_C = 20.0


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
    stamps = frame["Date/Time"].astype(str).str.strip()
    cleaned = stamps.str.strip().str.replace(r"\s+", " ", regex=True)
    parsed = pd.to_datetime("2020/" + cleaned, format="%Y/%m/%d %H:%M:%S", errors="coerce")
    ok = parsed.notna()
    if not ok.any():
        raise RuntimeError("Could not parse EnergyPlus Date/Time stamps for alignment")
    parsed = parsed[ok].reset_index(drop=True)
    temps = pd.to_numeric(frame.loc[ok, col], errors="coerce").reset_index(drop=True)
    return pd.DataFrame(
        {
            "time_s": (parsed - parsed.iloc[0]).dt.total_seconds(),
            "T_C": temps,
        }
    )


def run_modelica_freefloat() -> pd.DataFrame:
    from derive_parameters import main as write_params  # noqa: WPS433
    from omc_util import simulate  # noqa: WPS433

    write_params()
    t0_k = INITIAL_ZONE_C + 273.15
    rows = simulate(
        "LittleHouse.Stage06_DetailedFreeFloat",
        stop=259200,
        intervals=72,
        parameters={"plant.TAir_start": t0_k},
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
        "initial_zone_c": INITIAL_ZONE_C,
        "hours_aligned": int(len(merged)),
        "modelica_model": "LittleHouse.Stage06_DetailedFreeFloat",
        "temperature_bias_c": float(err.mean()),
        "temperature_rmse_c": float(np.sqrt(np.mean(err**2))),
        "rmse_limit_c": FREEFLOAT_RMSE_LIMIT_C,
        "passes_rmse_limit": float(np.sqrt(np.mean(err**2))) <= FREEFLOAT_RMSE_LIMIT_C,
    }


def main() -> dict:
    RESULTS.mkdir(parents=True, exist_ok=True)
    ep = run_energyplus_freefloat()
    mo = run_modelica_freefloat()
    ep.to_csv(RESULTS / "freefloat_ep_hourly.csv", index=False, encoding="utf-8")
    mo.to_csv(RESULTS / "freefloat_modelica.csv", index=False, encoding="utf-8")
    report = align_and_score(ep, mo)
    (RESULTS / "freefloat_compare.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(
        f"Free float RMSE={report['temperature_rmse_c']:.2f} C "
        f"(limit {FREEFLOAT_RMSE_LIMIT_C} C, {report['hours_aligned']} aligned samples)"
    )
    if not report["passes_rmse_limit"]:
        raise SystemExit(f"FAIL: free-float RMSE exceeds {FREEFLOAT_RMSE_LIMIT_C} C")
    return report


if __name__ == "__main__":
    main()