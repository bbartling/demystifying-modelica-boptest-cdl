"""Numerical Python/Modelica parity and physical approximation vs EnergyPlus."""
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent / "tutorial02"))
from house_rc import sampled_interval_means  # noqa: E402
DATA, BUILD, RESULTS = ROOT/"data", ROOT/"build", ROOT/"results"


def rmse(error):
    return float(np.sqrt(np.mean(np.square(error))))


def modelica_hourly_means(name, timestamps, dt):
    data = pd.read_csv(BUILD/name/"RoomWeather_res.csv")
    data = data.drop_duplicates("time", keep="last").sort_values("time")
    if data.empty or not np.all(np.isfinite(data[["time", "TRoomC"]].to_numpy(dtype=float))):
        raise RuntimeError(f"Modelica {name} output is empty or non-finite")
    return sampled_interval_means(data["time"], data["TRoomC"], timestamps, dt)


def main():
    RESULTS.mkdir(parents=True, exist_ok=True)
    df = pd.read_csv(DATA/"python_predictions.csv")
    times = df["time"].to_numpy(dtype=float)
    for name in ("baseline", "calibrated"):
        df[f"modelica_{name}_C"] = modelica_hourly_means(name, times, float(np.diff(times)[0]))
        difference = df[f"modelica_{name}_C"]-df[f"python_{name}_C"]
        peak = float(np.max(np.abs(difference)))
        print(f"Python vs Modelica {name} maximum difference: {peak:.8f} C")
        if peak > 0.01:
            raise AssertionError(f"Numerical parity failed: {name}")
    print("PASS: Python and Modelica numerical parity")

    rows = []
    for period in ("calibration", "validation"):
        mask = df["dataset"].eq(period)
        if period == "calibration":
            mask &= df["time"].gt(0)
        for name in ("baseline", "calibrated"):
            error = (df.loc[mask, f"modelica_{name}_C"]-df.loc[mask, "zone_C"]).to_numpy()
            rows.append({
                "dataset": period, "model": name,
                "MAE_F": float(np.mean(np.abs(error))*1.8),
                "RMSE_F": rmse(error)*1.8,
                "Bias_F": float(np.mean(error)*1.8),
                "MaxError_F": float(np.max(np.abs(error))*1.8),
            })
    metrics = pd.DataFrame(rows)
    metrics.to_csv(RESULTS/"metrics.csv", index=False)
    df.to_csv(RESULTS/"comparison.csv", index=False)
    print(metrics.round(3).to_string(index=False))

    hours = times/3600
    split = float(df.loc[df["dataset"].eq("validation"), "time"].iloc[0])/3600
    fig, ax = plt.subplots(figsize=(13, 6))
    ax.plot(hours, df["outdoor_C"]*1.8+32, label="Chicago outdoor", linestyle="--")
    ax.plot(hours, df["zone_C"]*1.8+32, label="EnergyPlus house (free-floating)", linewidth=2)
    for name in ("baseline", "calibrated"):
        ax.plot(hours, df[f"modelica_{name}_C"]*1.8+32, label=f"Modelica {name}")
    ax.axvline(split, linestyle=":", label="Hold-out validation begins")
    ax.set(xlabel="Hours from first hourly record", ylabel="Temperature (F)",
           title="Lesson 01 house: EnergyPlus vs Modelica, time constant calibration")
    ax.grid(alpha=.3)
    ax.legend()
    fig.tight_layout()
    save_figure(fig, "temperature_comparison.png")
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(13, 4))
    for name in ("baseline", "calibrated"):
        ax.plot(hours, (df[f"modelica_{name}_C"]-df["zone_C"])*1.8, label=f"{name} error")
    ax.axhline(0, linestyle="--")
    ax.axvline(split, linestyle=":", label="Validation begins")
    ax.set(xlabel="Hours", ylabel="Modelica minus EnergyPlus (F)",
           title="Room temperature prediction error")
    ax.grid(alpha=.3)
    ax.legend()
    fig.tight_layout()
    save_figure(fig, "model_error.png")
    plt.close(fig)
    print(f"PASS: Results in {RESULTS}")


def save_figure(fig, name):
    """results/ stays gitignored; images/ is the copy embedded in the README."""
    images = ROOT / "images"
    images.mkdir(exist_ok=True)
    fig.savefig(images / name, dpi=150)
    fig.savefig(RESULTS / name, dpi=150)


if __name__ == "__main__":
    main()
