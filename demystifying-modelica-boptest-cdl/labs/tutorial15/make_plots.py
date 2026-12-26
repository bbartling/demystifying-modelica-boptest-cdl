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
    lumped = RESULTS / "cdl_lumped_trace.csv"
    detailed = RESULTS / "cdl_detailed_trace.csv"
    if lumped.is_file() and detailed.is_file():
        a = pd.read_csv(lumped)
        b = pd.read_csv(detailed)
        n = min(len(a), len(b))
        plt.figure(figsize=(7, 3))
        plt.plot(a["time_s"].iloc[:n] / 3600, a["TRoom_C"].iloc[:n], label="Lumped + external CDL")
        plt.plot(b["time_s"].iloc[:n] / 3600, b["TRoom_C"].iloc[:n], label="Detailed + replay")
        plt.xlabel("hours")
        plt.ylabel("zone temp (C)")
        plt.title("CDL co-sim temperatures")
        plt.legend()
        plt.tight_layout()
        plt.savefig(IMAGES / "cdl_temperature.png", dpi=120)
        plt.close()
        if "QHvac_W" in b.columns:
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