"""Optional exercise: fit tau and C together on the calibration week.

The main lesson holds C at its envelope value and fits tau. Here both are free,
and the fit starts from three different points to check optimizer repeatability
with prescribed window solar gain (Qsun/C). Run this exercise separately.

Run after labs/tutorial03/run_all.py:  python labs/tutorial03/scripts/free_fit.py
"""
import json
import sys
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy.optimize import minimize, minimize_scalar

sys.path.insert(0, str(Path(__file__).resolve().parent))
import calibrate  # noqa: E402  (the lesson's exact RC solver and house physics)

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT/"data"


def main():
    df = pd.read_csv(DATA/"weather.csv")
    times = df["time"].to_numpy(dtype=float)
    outdoor = df["outdoor_C"].to_numpy(dtype=float)
    reference = df["zone_C"].to_numpy(dtype=float)
    solar = df["solar_W"].to_numpy(dtype=float)
    cal = df["dataset"].eq("calibration").to_numpy(copy=True)
    cal[0] = False                      # record zero is the initial state
    val = df["dataset"].eq("validation").to_numpy()
    c0, tau0 = calibrate.HOUSE["C_J_per_K"], calibrate.HOUSE["tau_s"]

    def predict(tau, c):
        return calibrate.rc_solution(tau, times, outdoor, reference[0], solar, capacitance=c)

    def objective(log_params):
        tau, c = np.exp(log_params)
        return calibrate.rmse(reference[cal], predict(tau, c)[cal])

    rows = []
    for label, start in (("physics", (tau0, c0)), ("0.5 tau, 2 C", (0.5*tau0, 2*c0)),
                         ("2 tau, 0.5 C", (2*tau0, 0.5*c0))):
        fit = minimize(objective, np.log(start), method="Nelder-Mead",
                       options={"xatol": 1e-6, "fatol": 1e-9, "maxiter": 2000})
        tau, c = np.exp(fit.x)
        estimate = predict(tau, c)
        rows.append({"start": label, "start_tau_h": start[0]/3600, "start_C_MJ_per_K": start[1]/1e6,
                     "tau_h": tau/3600, "C_MJ_per_K": c/1e6, "UA_W_per_K": c/tau,
                     "calibration_rmse_C": calibrate.rmse(reference[cal], estimate[cal]),
                     "validation_rmse_C": calibrate.rmse(reference[val], estimate[val]),
                     "evaluations": int(fit.nfev), "converged": bool(fit.success)})

    print(f"Envelope (Lesson 02): tau {tau0/3600:.2f} h, C {c0/1e6:.2f} MJ/K, "
          f"UA {calibrate.HOUSE['UA_W_per_K']:.2f} W/K")
    for label, tau_key in (("baseline (physics tau, C fixed)", "baseline"), ("calibrated (C fixed)", "optimal")):
        c = json.loads((DATA/"calibration.json").read_text(encoding="utf-8"))
        tau = c[f"{tau_key}_tau_seconds"]
        estimate = predict(tau, c0)
        print(f"{label}: tau {tau/3600:.2f} h, C {c0/1e6:.2f} MJ/K, UA {c0/tau:.2f} W/K, "
              f"calibration RMSE {calibrate.rmse(reference[cal], estimate[cal]):.3f} C, "
              f"validation RMSE {calibrate.rmse(reference[val], estimate[val]):.3f} C")
    print("\nFree fit of tau and C on the calibration week:")
    table = pd.DataFrame(rows)
    print(table.round(3).to_string(index=False))
    table.to_csv(ROOT/"results"/"free_fit.csv", index=False)
    print("\nWrote labs/tutorial03/results/free_fit.csv")
    if not table["converged"].all():
        raise SystemExit("At least one optimizer run failed to converge. Inspect free_fit.csv.")
    if table["tau_h"].max() - table["tau_h"].min() > 0.01 or table["C_MJ_per_K"].max() - table["C_MJ_per_K"].min() > 0.01:
        print("The fitted parameters depend on the starting point in this run.")
    else:
        print("All three starts converged to similar parameter estimates for this dataset.")

    # Profile only the calibration week. At each fixed C, give tau its best fit.
    best = table.loc[table["calibration_rmse_C"].idxmin()]
    fitted_c = best["C_MJ_per_K"] * 1e6
    capacities = np.unique(np.r_[np.geomspace(min(c0, fitted_c)/2, max(c0, fitted_c)*2, 45), fitted_c, c0])
    errors = []
    for capacity in capacities:
        profile = minimize_scalar(lambda log_tau: objective((log_tau, np.log(capacity))),
                                  bounds=np.log([600, 30*86400]), method="bounded")
        if not profile.success:
            raise RuntimeError(profile.message)
        errors.append(profile.fun)
    fig, ax = plt.subplots()
    ax.semilogx(capacities/1e6, errors)
    ax.axvline(fitted_c/1e6, linestyle=":", label="Free fit", color="tab:orange")
    ax.axvline(c0/1e6, linestyle="--", label="Envelope estimate", color="tab:green")
    ax.set(xlabel="Fixed heat capacity (MJ/K)", ylabel="Week 1 temperature RMSE (°C)",
           title="How much does the fit change when heat capacity changes?")
    ax.legend()
    fig.tight_layout()
    fig.savefig(ROOT/"results"/"capacity_profile.png", dpi=150)
    plt.close(fig)
    print("Wrote labs/tutorial03/results/capacity_profile.png")


if __name__ == "__main__":
    main()
