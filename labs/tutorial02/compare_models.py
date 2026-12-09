from pathlib import Path

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt


ROOT = Path(__file__).resolve().parent

EPLUS_CSV = ROOT / "energyplus" / "weather.csv"

MODELICA_CSV = ROOT / "RoomWeather_res.csv"


# --------------------------------------------------
# Load simulation results
# --------------------------------------------------

eplus = pd.read_csv(EPLUS_CSV)

modelica = pd.read_csv(MODELICA_CSV)


# --------------------------------------------------
# Align simulation timestamps
# --------------------------------------------------

# Modelica may produce multiple rows at event times.

modelica = (
    modelica
    .drop_duplicates(subset="time", keep="last")
    .sort_values("time")
)

eplus = eplus.sort_values("time")

modelica_at_eplus_times = np.interp(
    eplus["time"],
    modelica["time"],
    modelica["TRoomC"],
)


# --------------------------------------------------
# Engineering calculations
# --------------------------------------------------

comparison = pd.DataFrame({

    "time": eplus["time"],

    "hours": eplus["time"] / 3600,

    "datetime": eplus["datetime"],

    "outdoor_C": eplus["outdoor_C"],

    "energyplus_C": eplus["zone_C"],

    "modelica_C": modelica_at_eplus_times,

})


comparison["error_C"] = (
    comparison["modelica_C"]
    - comparison["energyplus_C"]
)


error = comparison["error_C"]

mae = np.mean(np.abs(error))

rmse = np.sqrt(np.mean(error ** 2))

max_error = np.max(np.abs(error))

bias = np.mean(error)


# --------------------------------------------------
# Convert temperatures to Fahrenheit
# --------------------------------------------------

for col in [
    "outdoor",
    "energyplus",
    "modelica",
]:

    comparison[f"{col}_F"] = (
        comparison[f"{col}_C"] * 1.8 + 32
    )


comparison["error_F"] = (
    comparison["error_C"] * 1.8
)


# --------------------------------------------------
# Report
# --------------------------------------------------

print("=" * 60)
print("MODELICA VS ENERGYPLUS")
print("=" * 60)

print(f"EnergyPlus samples: {len(eplus)}")
print(f"Modelica samples: {len(modelica)}")

print(f"MAE:       {mae:.3f} C / {mae * 1.8:.3f} F")
print(f"RMSE:      {rmse:.3f} C / {rmse * 1.8:.3f} F")
print(f"Max error: {max_error:.3f} C")
print(f"Mean bias: {bias:.3f} C")


# --------------------------------------------------
# Save comparison dataset
# --------------------------------------------------

comparison.to_csv(
    ROOT / "comparison.csv",
    index=False
)


# --------------------------------------------------
# Plot 1: Temperature comparison
# --------------------------------------------------

fig, ax = plt.subplots(figsize=(14, 6))

ax.plot(
    comparison["hours"],
    comparison["outdoor_F"],
    label="Chicago outdoor temperature",
    color="gray",
    linestyle="--",
)

ax.plot(
    comparison["hours"],
    comparison["energyplus_F"],
    label="EnergyPlus house (free-floating)",
    color="royalblue",
    linewidth=2,
)

ax.plot(
    modelica["time"] / 3600,
    modelica["TRoomF"],
    label="Modelica 1R1C house",
    color="darkorange",
    linewidth=2,
)

ax.set_title(
    "Lesson 01 house, free-floating: Modelica 1R1C vs EnergyPlus, Chicago Jan 1-7"
)

ax.set_xlabel("Simulation hours")
ax.set_ylabel("Temperature (F)")

ax.legend()
ax.grid(alpha=0.3)

fig.tight_layout()

fig.savefig(
    ROOT / "temperature_comparison.png",
    dpi=150
)


# --------------------------------------------------
# Plot 2: Model error
# --------------------------------------------------

fig2, ax2 = plt.subplots(figsize=(14, 4))

ax2.plot(
    comparison["hours"],
    comparison["error_F"],
    color="purple",
    label="Modelica minus EnergyPlus",
)

ax2.axhline(
    0,
    color="black",
    linestyle="--",
)

ax2.set_title(
    f"Temperature Error | RMSE = {rmse * 1.8:.2f} F"
)

ax2.set_xlabel("Simulation hours")
ax2.set_ylabel("Temperature error (F)")

ax2.grid(alpha=0.3)
ax2.legend()

fig2.tight_layout()

fig2.savefig(
    ROOT / "model_error.png",
    dpi=150
)

# Figures are saved above; only open a window when a display is available.
if plt.get_backend().lower() != "agg":
    plt.show()
