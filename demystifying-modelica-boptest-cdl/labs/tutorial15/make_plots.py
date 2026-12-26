"""Comparison plots for Lesson 15 (writes results/images/)."""
from __future__ import annotations

import json
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd

ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "results"
IMAGES = RESULTS / "images"


def main() -> None:
    IMAGES.mkdir(parents=True, exist_ok=True)
    ff = RESULTS / "freefloat_compare.json"
    if ff.is_file():
        data = json.loads(ff.read_text(encoding="utf-8"))
        plt.figure(figsize=(6, 3))
        plt.title(f"Free float RMSE {data['temperature_rmse_c']:.2f} C")
        plt.xlabel("Metric")
        plt.bar(["RMSE"], [data["temperature_rmse_c"]], color="#2563eb")
        plt.ylabel("degC")
        plt.tight_layout()
        plt.savefig(IMAGES / "freefloat_rmse.png", dpi=120)
        plt.close()
    cal = RESULTS / "calibration_synthetic.json"
    if cal.is_file():
        report = json.loads(cal.read_text(encoding="utf-8"))
        ep = report["energyplus"]
        mo = report["modelica_stage06"]
        plt.figure(figsize=(7, 3))
        labels = ["EP before", "EP after", "Modelica before", "Modelica after"]
        vals = [ep["before"]["cvrmse_pct"], ep["after"]["cvrmse_pct"], mo["before"]["cvrmse_pct"], mo["after"]["cvrmse_pct"]]
        plt.bar(labels, vals, color=["#94a3b8", "#16a34a", "#94a3b8", "#2563eb"])
        plt.ylabel("CV(RMSE) %")
        plt.title("Guideline 14 (train months, synthetic)")
        plt.xticks(rotation=15, ha="right")
        plt.tight_layout()
        plt.savefig(IMAGES / "gl14_cvrmse.png", dpi=120)
        plt.close()
    ep_trace = RESULTS / "cdl_ep_trace.csv"
    detailed = RESULTS / "cdl_modelica_closed_trace.csv"
    ff_ep = RESULTS / "freefloat_ep_hourly.csv"
    ff_mo = RESULTS / "freefloat_modelica.csv"
    if ff_ep.is_file() and ff_mo.is_file():
        a = pd.read_csv(ff_ep)
        b = pd.read_csv(ff_mo)
        n = min(len(a), len(b))
        plt.figure(figsize=(7, 3))
        plt.plot(a["time_s"].iloc[:n] / 3600, a["T_C"].iloc[:n], label="EnergyPlus free float")
        plt.plot(b["time_s"].iloc[:n] / 3600, b["T_C"].iloc[:n], label="Modelica MixedAir free float")
        plt.xlabel("hours")
        plt.ylabel("zone temp (C)")
        plt.title("Free-float comparison (January)")
        plt.legend()
        plt.tight_layout()
        plt.savefig(IMAGES / "freefloat_temperature.png", dpi=120)
        plt.close()
    if ep_trace.is_file() and detailed.is_file():
        a = pd.read_csv(ep_trace)
        b = pd.read_csv(detailed)
        temp_col = "zone_C" if "zone_C" in a.columns else None
        if temp_col is None:
            temp_col = next((c for c in a.columns if "Zone" in c and "Temperature" in c), a.columns[-1])
        time_col = "time_s" if "time_s" in a.columns else a.columns[0]
        n = min(len(a), len(b))
        plt.figure(figsize=(7, 3))
        plt.plot(b["time_s"].iloc[:n] / 3600, b["TRoom_C"].iloc[:n], label="Modelica closed-loop CDL")
        if temp_col:
            plt.plot(
                pd.to_numeric(a[time_col], errors="coerce").iloc[:n] / 3600,
                pd.to_numeric(a[temp_col], errors="coerce").iloc[:n],
                label="EnergyPlus closed-loop CDL",
                alpha=0.85,
            )
        plt.xlabel("hours")
        plt.ylabel("zone temp (C)")
        plt.title("CDL co-sim temperatures")
        plt.legend()
        plt.tight_layout()
        plt.savefig(IMAGES / "cdl_temperature.png", dpi=120)
        plt.close()
        if "QHvac_W" in b.columns and "heating" not in b.columns:
            plt.figure(figsize=(7, 3))
            plt.plot(b["time_s"].iloc[:n] / 3600, b["QHvac_W"].iloc[:n], label="QHvac")
            if "QInf_W" in b.columns:
                plt.plot(b["time_s"].iloc[:n] / 3600, b["QInf_W"].iloc[:n], label="QInf")
            plt.xlabel("hours")
            plt.ylabel("W")
            plt.title("Detailed Modelica heat flows")
            plt.legend()
            plt.tight_layout()
            plt.savefig(IMAGES / "cdl_heatflows.png", dpi=120)
            plt.close()
    print(f"Wrote plots under {IMAGES}")


if __name__ == "__main__":
    main()