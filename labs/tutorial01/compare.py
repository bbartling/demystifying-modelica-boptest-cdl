"""Compare Lesson 01's OpenStudio runs with Lesson 00's EnergyPlus box.

Reads monthly meters from each run's eplusout.sql (SQLite), then runs a matched
Lesson 00 IDF reference using the same selected ACH and lighting as OpenStudio.
This keeps the software comparison valid even when the optimizer selects an
off-grid answer. Scores both
OpenStudio models against Lesson 00's synthetic bills with the same ASHRAE
Guideline 14 monthly NMBE and CV(RMSE) formulas and limits:
|NMBE| <= 5% and CV(RMSE) <= 15% for each fuel (hourly data would use 10% and 30%).
"""
import sqlite3
import sys
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd

ROOT = Path(__file__).resolve().parent
LESSON00 = ROOT.parent / "tutorial00" / "results"
RESULTS = ROOT / "results"
sys.path.insert(0, str(ROOT))
from house_parameters import load_house_parameters  # noqa: E402
sys.path.insert(0, str(ROOT.parent / "tutorial00"))
from run_energyplus import simulate  # noqa: E402
GL14_MONTHLY_NMBE_LIMIT = 5.0
GL14_MONTHLY_CVRMSE_LIMIT = 15.0
GL14_TEXT = f"GL14 monthly: |NMBE| <= {GL14_MONTHLY_NMBE_LIMIT:g}%, CV(RMSE) <= {GL14_MONTHLY_CVRMSE_LIMIT:g}%"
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
    wide = rows.pivot(index="month", columns="meter", values="joules")
    required = ("Electricity:Facility", "NaturalGas:Facility", "Cooling:Electricity",
                "InteriorLights:Electricity", "InteriorEquipment:Electricity")
    missing = [meter for meter in required if meter not in wide.columns or wide[meter].isna().any()]
    if missing or list(wide.index) != list(range(1, 13)):
        raise RuntimeError(f"Incomplete monthly meters in {sql}: missing={missing}, months={list(wide.index)}")
    out = pd.DataFrame({"month": wide.index})
    out["electricity_kwh"] = wide["Electricity:Facility"].to_numpy() / J_PER_KWH
    out["gas_therms"] = wide["NaturalGas:Facility"].to_numpy() / J_PER_THERM
    out["cooling_kwh"] = wide["Cooling:Electricity"].to_numpy() / J_PER_KWH
    out["lights_plugs_kwh"] = (wide["InteriorLights:Electricity"] + wide["InteriorEquipment:Electricity"]).to_numpy() / J_PER_KWH
    return out


def gl14(bills, model):
    n, p = len(bills), 1
    if n != 12 or len(model) != 12 or not bills.notna().all() or not model.notna().all():
        raise ValueError("Guideline 14 monthly comparison requires 12 complete bill and model values")
    resid = bills - model
    nmbe = 100 * resid.sum() / ((n - p) * bills.mean())
    cv = 100 * (((resid ** 2).sum() / (n - p)) ** 0.5) / bills.mean()
    return nmbe, cv


def passes(nmbe, cv):
    return abs(nmbe) <= GL14_MONTHLY_NMBE_LIMIT and cv <= GL14_MONTHLY_CVRMSE_LIMIT


HOUSE, PARAMETER_SOURCE = load_house_parameters()
SOURCE = PARAMETER_SOURCE["source"]
SRC_ACH, SRC_LIGHTS = HOUSE["infiltration_ach"], HOUSE["lights_w_m2"]
print(f"Calibration inputs: {SOURCE}: {SRC_ACH:.3f} ACH, {SRC_LIGHTS:.2f} W/m2")
bills = pd.read_csv(LESSON00 / "utility_bills.csv")
lesson00 = simulate("tutorial01_matched_reference", SRC_ACH, SRC_LIGHTS)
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
for name, frame, src, ach, lights in [
        ("Lesson 00 box (EnergyPlus IDF, matched inputs)", lesson00, SOURCE, SRC_ACH, SRC_LIGHTS),
        ("Lesson 01 box (OpenStudio)", box, SOURCE, SRC_ACH, SRC_LIGHTS),
        ("Lesson 01 house (roof, window, door)", house, SOURCE, SRC_ACH, SRC_LIGHTS)]:
    e_nmbe, e_cv = gl14(bills["electricity_kwh"], frame["electricity_kwh"])
    g_nmbe, g_cv = gl14(bills["gas_therms"], frame["gas_therms"])
    summary.append({
        "model": name,
        "calibration_source": src,
        "infiltration_ach": round(ach, 3),
        "lighting_w_per_m2": round(lights, 2),
        "electricity_kwh": round(frame["electricity_kwh"].sum(), 1),
        "gas_therms": round(frame["gas_therms"].sum(), 1),
        "elec_nmbe_pct": round(e_nmbe, 2), "elec_cvrmse_pct": round(e_cv, 2),
        "gas_nmbe_pct": round(g_nmbe, 2), "gas_cvrmse_pct": round(g_cv, 2),
        "gl14_monthly_nmbe_limit_pct": GL14_MONTHLY_NMBE_LIMIT,
        "gl14_monthly_cvrmse_limit_pct": GL14_MONTHLY_CVRMSE_LIMIT,
        "elec_passes_gl14_monthly": bool(passes(e_nmbe, e_cv)),
        "gas_passes_gl14_monthly": bool(passes(g_nmbe, g_cv)),
        "passes_gl14_monthly": bool(passes(e_nmbe, e_cv) and passes(g_nmbe, g_cv)),
    })
summary = pd.DataFrame(summary)
summary.to_csv(RESULTS / "summary.csv", index=False)
print()
print(summary.to_string(index=False))
for name, frame in [("box", box), ("house", house)]:
    print(f"{name}: cooling {frame['cooling_kwh'].sum():.1f} kWh, lights + plugs {frame['lights_plugs_kwh'].sum():.1f} kWh")

fig, axes = plt.subplots(1, 2, figsize=(14, 6.2))
stats = summary.set_index("model")
names = (("Lesson 00 box (EnergyPlus IDF, matched inputs)", "L00 box"), ("Lesson 01 box (OpenStudio)", "L01 box"),
         ("Lesson 01 house (roof, window, door)", "L01 house"))
for ax, col, unit, fuel in [(axes[0], "kwh", "kWh", "elec"), (axes[1], "therms", "therms", "gas")]:
    bill_col = "electricity_kwh" if col == "kwh" else "gas_therms"
    ax.bar(bills["month"], bills[bill_col], color="0.85", label="Lesson 00 synthetic bills")
    ax.plot(table["month"], table[f"lesson00_{col}"], "k-", label="Lesson 00 box (matched inputs, IDF)")
    ax.plot(table["month"], table[f"box_{col}"], "b--", label="Lesson 01 box (OpenStudio)")
    ax.plot(table["month"], table[f"house_{col}"], "r-o", ms=3, label="Lesson 01 house (roof, window, door)")
    lines = [GL14_TEXT]
    for full, short in names:
        r = stats.loc[full]
        n, c = r[f"{fuel}_nmbe_pct"], r[f"{fuel}_cvrmse_pct"]
        lines.append(f"{short:<9} NMBE {n:+.2f}%  CV(RMSE) {c:.2f}%  {'pass' if passes(n, c) else 'FAIL'}")
    ax.text(0.5, 0.97, "\n".join(lines), transform=ax.transAxes, ha="center", va="top", fontsize=8,
            family="monospace", bbox=dict(boxstyle="round", facecolor="white", edgecolor="0.6", alpha=0.95))
    ax.set_ylim(0, max(bills[bill_col].max(), table[f"house_{col}"].max()) * 1.6)
    ax.set_xlabel("Month")
    ax.set_ylabel(unit)
    ax.set_xticks(range(1, 13))
    ax.set_title("Monthly electricity (kWh)" if col == "kwh" else "Monthly natural gas (therms)")
handles, labels = axes[0].get_legend_handles_labels()
fig.legend(handles, labels, loc="lower center", ncol=4, fontsize=9, frameon=False)
fig.suptitle("Lesson 01: OpenStudio box and house vs Lesson 00 bills (Chicago O'Hare TMY3)\n"
             f"Inputs from {SOURCE}: {SRC_ACH:.3f} ACH, {SRC_LIGHTS:.2f} W/m2")
fig.tight_layout(rect=(0, 0.07, 1, 1))
fig.savefig(RESULTS / "monthly_comparison.png", dpi=150)

box_err = abs(box["electricity_kwh"].sum() / lesson00["electricity_kwh"].sum() - 1)
gas_err = abs(box["gas_therms"].sum() / lesson00["gas_therms"].sum() - 1)
print(f"\nOpenStudio box vs Lesson 00 box: electricity {100 * box_err:.2f}% apart, gas {100 * gas_err:.2f}% apart")
if box_err > 0.02 or gas_err > 0.05:
    raise SystemExit("FAIL: the OpenStudio box should reproduce Lesson 00 (2% electricity, 5% gas)")
print("PASS: the OpenStudio rebuild reproduces the Lesson 00 box")
