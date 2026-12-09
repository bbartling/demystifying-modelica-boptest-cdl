"""Compare Lesson 01's OpenStudio runs with Lesson 00's EnergyPlus box.

Reads monthly meters from each run's eplusout.sql (SQLite) and Lesson 00's
results/truth_monthly.csv (the calibrated 0.40 ACH, 8 W/m2 box).
Scores both OpenStudio models against Lesson 00's synthetic bills with the
same Guideline 14 monthly NMBE and CV(RMSE) formulas.
"""
import sqlite3
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd

ROOT = Path(__file__).resolve().parent
LESSON00 = ROOT.parent / "tutorial00" / "results"
RESULTS = ROOT / "results"
J_PER_KWH = 3.6e6
J_PER_THERM = 105505585.262
QUERY = """
SELECT t.Month AS month, d.Name AS meter, SUM(r.Value) AS joules
FROM ReportData r
JOIN ReportDataDictionary d ON r.ReportDataDictionaryIndex = d.ReportDataDictionaryIndex
JOIN Time t ON r.TimeIndex = t.TimeIndex
JOIN EnvironmentPeriods e ON t.EnvironmentPeriodIndex = e.EnvironmentPeriodIndex
WHERE d.ReportingFrequency = 'Monthly' AND e.EnvironmentType = 3
GROUP BY t.Month, d.Name
"""


def monthly(variant):
    sql = ROOT / "openstudio" / variant / "run" / "eplusout.sql"
    with sqlite3.connect(sql) as con:
        rows = pd.read_sql_query(QUERY, con)
    wide = rows.pivot(index="month", columns="meter", values="joules").fillna(0.0)
    out = pd.DataFrame({"month": wide.index})
    out["electricity_kwh"] = wide["Electricity:Facility"].to_numpy() / J_PER_KWH
    out["gas_therms"] = wide["NaturalGas:Facility"].to_numpy() / J_PER_THERM
    out["cooling_kwh"] = wide["Cooling:Electricity"].to_numpy() / J_PER_KWH
    out["lights_plugs_kwh"] = (wide["InteriorLights:Electricity"] + wide["InteriorEquipment:Electricity"]).to_numpy() / J_PER_KWH
    return out


def gl14(bills, model):
    n, p = len(bills), 1
    resid = bills - model
    nmbe = 100 * resid.sum() / ((n - p) * bills.mean())
    cv = 100 * (((resid ** 2).sum() / (n - p)) ** 0.5) / bills.mean()
    return nmbe, cv


lesson00 = pd.read_csv(LESSON00 / "truth_monthly.csv")
bills = pd.read_csv(LESSON00 / "utility_bills.csv")
box, house = monthly("box"), monthly("house")
RESULTS.mkdir(exist_ok=True)

table = pd.DataFrame({
    "month": lesson00["month"],
    "lesson00_kwh": lesson00["electricity_kwh"], "box_kwh": box["electricity_kwh"], "house_kwh": house["electricity_kwh"],
    "lesson00_therms": lesson00["gas_therms"], "box_therms": box["gas_therms"], "house_therms": house["gas_therms"],
})
table.to_csv(RESULTS / "monthly_comparison.csv", index=False)
print(table.round(1).to_string(index=False))

summary = []
for name, frame in [("Lesson 00 box (EnergyPlus IDF)", lesson00), ("Lesson 01 box (OpenStudio)", box),
                    ("Lesson 01 house (roof, window, door)", house)]:
    e_nmbe, e_cv = gl14(bills["electricity_kwh"], frame["electricity_kwh"])
    g_nmbe, g_cv = gl14(bills["gas_therms"], frame["gas_therms"])
    summary.append({
        "model": name,
        "electricity_kwh": round(frame["electricity_kwh"].sum(), 1),
        "gas_therms": round(frame["gas_therms"].sum(), 1),
        "elec_nmbe_pct": round(e_nmbe, 2), "elec_cvrmse_pct": round(e_cv, 2),
        "gas_nmbe_pct": round(g_nmbe, 2), "gas_cvrmse_pct": round(g_cv, 2),
        "passes_gl14_monthly": bool(abs(e_nmbe) <= 5 and e_cv <= 15 and abs(g_nmbe) <= 5 and g_cv <= 15),
    })
summary = pd.DataFrame(summary)
summary.to_csv(RESULTS / "summary.csv", index=False)
print()
print(summary.to_string(index=False))
for name, frame in [("box", box), ("house", house)]:
    print(f"{name}: cooling {frame['cooling_kwh'].sum():.1f} kWh, lights + plugs {frame['lights_plugs_kwh'].sum():.1f} kWh")

fig, axes = plt.subplots(1, 2, figsize=(11, 4))
for ax, col, unit in [(axes[0], "kwh", "kWh"), (axes[1], "therms", "therms")]:
    ax.bar(bills["month"], bills["electricity_kwh" if col == "kwh" else "gas_therms"], color="0.85", label="Lesson 00 synthetic bills")
    ax.plot(table["month"], table[f"lesson00_{col}"], "k-", label="Lesson 00 box")
    ax.plot(table["month"], table[f"box_{col}"], "b--", label="Lesson 01 box")
    ax.plot(table["month"], table[f"house_{col}"], "r-o", ms=3, label="Lesson 01 house")
    ax.set_xlabel("Month")
    ax.set_ylabel(unit)
ax.legend(fontsize=8)
fig.tight_layout()
fig.savefig(RESULTS / "monthly_comparison.png", dpi=120)

box_err = abs(box["electricity_kwh"].sum() / lesson00["electricity_kwh"].sum() - 1)
gas_err = abs(box["gas_therms"].sum() / lesson00["gas_therms"].sum() - 1)
print(f"\nOpenStudio box vs Lesson 00 box: electricity {100 * box_err:.2f}% apart, gas {100 * gas_err:.2f}% apart")
if box_err > 0.02 or gas_err > 0.05:
    raise SystemExit("FAIL: the OpenStudio box should reproduce Lesson 00 (2% electricity, 5% gas)")
print("PASS: the OpenStudio rebuild reproduces the Lesson 00 box")
