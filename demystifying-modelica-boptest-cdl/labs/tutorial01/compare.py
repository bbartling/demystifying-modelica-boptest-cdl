"""Compare Lesson 01's OpenStudio runs with Lesson 00's EnergyPlus box.

Reads monthly meters from each run's eplusout.sql (SQLite), then runs a matched
Lesson 00 IDF reference using the same selected ACH and lighting as OpenStudio.
Scores OpenStudio models against Lesson 00's synthetic electric bills with ASHRAE
Guideline 14 monthly NMBE and CV(RMSE): |NMBE| <= 5% and CV(RMSE) <= 15%.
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
    required = (
        "Electricity:Facility",
        "Cooling:Electricity",
        "Heating:Electricity",
        "InteriorLights:Electricity",
        "InteriorEquipment:Electricity",
    )
    missing = [meter for meter in required if meter not in wide.columns or wide[meter].isna().any()]
    if missing or list(wide.index) != list(range(1, 13)):
        raise RuntimeError(f"Incomplete monthly meters in {sql}: missing={missing}, months={list(wide.index)}")
    out = pd.DataFrame({"month": wide.index})
    out["electricity_kwh"] = wide["Electricity:Facility"].to_numpy() / J_PER_KWH
    out["cooling_kwh"] = wide["Cooling:Electricity"].to_numpy() / J_PER_KWH
    out["heating_kwh"] = wide["Heating:Electricity"].to_numpy() / J_PER_KWH
    out["lights_plugs_kwh"] = (
        wide["InteriorLights:Electricity"] + wide["InteriorEquipment:Electricity"]
    ).to_numpy() / J_PER_KWH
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


def monthly_residuals(bills, models):
    """Model minus bill for each month, in kWh and percent. An annual total can hide months that cancel."""
    out = pd.DataFrame({"month": range(1, 13), "bill_kwh": list(bills)})
    if len(out) != 12 or not out["bill_kwh"].gt(0).all():
        raise ValueError("Monthly residuals need 12 positive bills")
    for name, values in models.items():
        values = list(values)
        if len(values) != 12 or pd.isna(values).any():
            raise ValueError(f"Monthly residuals need 12 complete values for {name}")
        out[f"{name}_kwh"] = [v - b for v, b in zip(values, out["bill_kwh"])]
        out[f"{name}_pct"] = 100 * out[f"{name}_kwh"] / out["bill_kwh"]
    return out


def residual_note(name, residuals):
    """One line: annual error beside the largest monthly errors in each direction."""
    pct = residuals.set_index("month")[f"{name}_pct"]
    annual = 100 * residuals[f"{name}_kwh"].sum() / residuals["bill_kwh"].sum()
    return (f"{name}: annual {annual:+.1f}%, months from {pct.min():+.1f}% (month {pct.idxmin()}) "
            f"to {pct.max():+.1f}% (month {pct.idxmax()})")


def main():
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
        "lesson00_kwh": lesson00["electricity_kwh"],
        "box_kwh": box["electricity_kwh"],
        "house_kwh": house["electricity_kwh"],
    })
    table.to_csv(RESULTS / "monthly_comparison.csv", index=False)
    print(table.round(1).to_string(index=False))

    summary = []
    for name, frame, src, ach, lights in [
            ("Lesson 00 box (EnergyPlus IDF, matched inputs)", lesson00, SOURCE, SRC_ACH, SRC_LIGHTS),
            ("Lesson 01 box (OpenStudio)", box, SOURCE, SRC_ACH, SRC_LIGHTS),
            ("Lesson 01 house (roof, window, door)", house, SOURCE, SRC_ACH, SRC_LIGHTS)]:
        e_nmbe, e_cv = gl14(bills["electricity_kwh"], frame["electricity_kwh"])
        summary.append({
            "model": name,
            "calibration_source": src,
            "infiltration_ach": round(ach, 3),
            "lighting_w_per_m2": round(lights, 2),
            "electricity_kwh": round(frame["electricity_kwh"].sum(), 1),
            "elec_nmbe_pct": round(e_nmbe, 2),
            "elec_cvrmse_pct": round(e_cv, 2),
            "gl14_monthly_nmbe_limit_pct": GL14_MONTHLY_NMBE_LIMIT,
            "gl14_monthly_cvrmse_limit_pct": GL14_MONTHLY_CVRMSE_LIMIT,
            "elec_passes_gl14_monthly": bool(passes(e_nmbe, e_cv)),
            "passes_gl14_monthly": bool(passes(e_nmbe, e_cv)),
        })
    residuals = monthly_residuals(bills["electricity_kwh"], {
        "lesson00": lesson00["electricity_kwh"], "box": box["electricity_kwh"], "house": house["electricity_kwh"]})
    residuals.to_csv(RESULTS / "monthly_residuals.csv", index=False)
    print("\nModel minus synthetic bill, by month (positive: the model uses more)")
    print(residuals.round(1).to_string(index=False))
    for name in ("lesson00", "box", "house"):
        print(residual_note(name, residuals))

    summary = pd.DataFrame(summary)
    summary.to_csv(RESULTS / "summary.csv", index=False)
    print()
    print(summary.to_string(index=False))
    for name, frame in [("box", box), ("house", house)]:
        print(
            f"{name}: cooling {frame['cooling_kwh'].sum():.1f} kWh, "
            f"heating {frame['heating_kwh'].sum():.1f} kWh, "
            f"lights + plugs {frame['lights_plugs_kwh'].sum():.1f} kWh"
        )

    fig, ax = plt.subplots(figsize=(9, 5))
    ax.bar(bills["month"], bills["electricity_kwh"], color="0.85", label="Lesson 00 synthetic bills")
    ax.plot(table["month"], table["lesson00_kwh"], "k-", label="Lesson 00 box (matched inputs, IDF)")
    ax.plot(table["month"], table["box_kwh"], "b--", label="Lesson 01 box (OpenStudio)")
    ax.plot(table["month"], table["house_kwh"], "r-o", ms=3, label="Lesson 01 house (roof, window, door)")
    stats = summary.set_index("model")
    lines = [GL14_TEXT]
    for full, short in (
        ("Lesson 00 box (EnergyPlus IDF, matched inputs)", "L00 box"),
        ("Lesson 01 box (OpenStudio)", "L01 box"),
        ("Lesson 01 house (roof, window, door)", "L01 house"),
    ):
        r = stats.loc[full]
        lines.append(
            f"{short:<9} NMBE {r['elec_nmbe_pct']:+.2f}%  "
            f"CV(RMSE) {r['elec_cvrmse_pct']:.2f}%  "
            f"{'pass' if passes(r['elec_nmbe_pct'], r['elec_cvrmse_pct']) else 'FAIL'}"
        )
    ax.text(
        0.5, 0.97, "\n".join(lines), transform=ax.transAxes, ha="center", va="top", fontsize=8,
        family="monospace", bbox=dict(boxstyle="round", facecolor="white", edgecolor="0.6", alpha=0.95),
    )
    ax.set_ylim(0, max(bills["electricity_kwh"].max(), table["house_kwh"].max()) * 1.55)
    ax.set_xlabel("Month")
    ax.set_ylabel("kWh")
    ax.set_xticks(range(1, 13))
    ax.set_title("Monthly electricity — OpenStudio vs EnergyPlus all-electric heat pump (Chicago O'Hare TMY3)")
    ax.legend(loc="upper left")
    fig.suptitle(f"Inputs from {SOURCE}: {SRC_ACH:.3f} ACH, {SRC_LIGHTS:.2f} W/m2")
    fig.tight_layout(rect=(0, 0, 1, 0.96))
    fig.savefig(RESULTS / "monthly_comparison.png", dpi=150)

    box_err = abs(box["electricity_kwh"].sum() / lesson00["electricity_kwh"].sum() - 1)
    print(f"\nOpenStudio box vs Lesson 00 box: electricity {100 * box_err:.2f}% apart")
    if box_err > 0.02:
        raise SystemExit("FAIL: the OpenStudio box should reproduce Lesson 00 within 2% electricity")
    print("PASS: the OpenStudio rebuild reproduces the Lesson 00 box (electric)")


if __name__ == "__main__":
    main()
