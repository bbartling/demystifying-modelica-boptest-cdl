"""Fit the house's thermal time constant tau=C/UA with SciPy.

The model is dT/dt = (Tout - T)/tau + Qsun/C, with C fixed from the house
(Lesson 02) and tau free. The baseline is the physics tau, C/UA, from
data/house_rc.json. Solve the 1R1C exactly for piecewise-linear hourly
forcing. Validation uses a held-out second week, without reinitializing the state.
"""
import json
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy.optimize import minimize_scalar

ROOT = Path(__file__).resolve().parents[1]
DATA, RESULTS = ROOT/"data", ROOT/"results"
HOUSE = json.loads((DATA/"house_rc.json").read_text(encoding="utf-8"))
BASELINE_TAU = HOUSE["tau_s"]
CAPACITANCE = HOUSE["C_J_per_K"]


def rc_solution(tau, times, outdoor, initial, solar=None, *, capacitance=CAPACITANCE):
    if not np.isfinite(tau) or tau <= 0:
        raise ValueError("tau must be finite and positive")
    if solar is not None:
        # Sun acts like a warmer outdoor temperature: Teff = Tout + Qsun*tau/C, still piecewise linear.
        outdoor = np.asarray(outdoor) + np.asarray(solar)*tau/capacitance
    result = np.empty(len(times), dtype=float)
    result[0] = initial
    for i in range(len(times)-1):
        dt = float(times[i+1]-times[i])
        if dt <= 0:
            raise ValueError("timestamps must strictly increase")
        u0, u1 = outdoor[i:i+2]
        slope = (u1-u0)/dt
        result[i+1] = u1-slope*tau+(result[i]-u0+slope*tau)*np.exp(-dt/tau)
    return result


def rmse(reference, estimate):
    return float(np.sqrt(np.mean(np.square(estimate-reference))))


def main():
    DATA.mkdir(exist_ok=True)
    RESULTS.mkdir(exist_ok=True)
    df = pd.read_csv(DATA/"weather.csv")
    if len(df) != 336 or df["dataset"].iloc[0] != "calibration" or df["dataset"].iloc[-1] != "validation":
        raise RuntimeError("Expected 336 hourly samples, split into two weeks")
    times = df["time"].to_numpy(dtype=float)
    outdoor = df["outdoor_C"].to_numpy(dtype=float)
    reference = df["zone_C"].to_numpy(dtype=float)
    solar = df["solar_W"].to_numpy(dtype=float)
    if not np.allclose(np.diff(times), 3600):
        raise RuntimeError("Expected 3600-second intervals")
    # copy=True: pandas >= 3 hands out read-only arrays (Copy-on-Write).
    cal = df["dataset"].eq("calibration").to_numpy(copy=True)
    cal[0] = False
    val = df["dataset"].eq("validation").to_numpy()
    history = []

    def objective(log_tau):
        tau = float(np.exp(log_tau))
        estimate = rc_solution(tau, times, outdoor, reference[0], solar)
        score = rmse(reference[cal], estimate[cal])
        history.append({"tau_seconds": tau, "calibration_rmse_C": score})
        return score

    optimum = minimize_scalar(
        objective, method="bounded",
        bounds=(np.log(600), np.log(30*86400)),
        options={"xatol": 1e-8, "maxiter": 500},
    )
    if not optimum.success:
        raise RuntimeError(optimum.message)
    tau = float(np.exp(optimum.x))
    baseline = rc_solution(BASELINE_TAU, times, outdoor, reference[0], solar)
    calibrated = rc_solution(tau, times, outdoor, reference[0], solar)
    scores = {
        "baseline_tau_seconds": BASELINE_TAU,
        "optimal_tau_seconds": tau,
        "optimal_tau_hours": tau/3600,
        "baseline_tau_hours": BASELINE_TAU/3600,
        "capacitance_J_per_K": CAPACITANCE,
        "physics_UA_W_per_K": HOUSE["UA_W_per_K"],
        "implied_UA_W_per_K": CAPACITANCE/tau,
        "baseline_calibration_rmse_C": rmse(reference[cal], baseline[cal]),
        "calibrated_calibration_rmse_C": rmse(reference[cal], calibrated[cal]),
        "baseline_validation_rmse_C": rmse(reference[val], baseline[val]),
        "calibrated_validation_rmse_C": rmse(reference[val], calibrated[val]),
        "optimizer_evaluations": int(optimum.nfev),
    }
    (DATA/"calibration.json").write_text(json.dumps(scores, indent=2)+"\n", encoding="utf-8")
    df["python_baseline_C"] = baseline
    df["python_calibrated_C"] = calibrated
    df.to_csv(DATA/"python_predictions.csv", index=False)
    pd.DataFrame(history).to_csv(RESULTS/"optimization_history.csv", index=False)

    candidate_tau = np.geomspace(600, 30*86400, 100)
    errors = [
        1.8*rmse(reference[cal], rc_solution(x, times, outdoor, reference[0], solar)[cal])
        for x in candidate_tau
    ]
    fig, ax = plt.subplots(figsize=(10, 5))
    ax.semilogx(candidate_tau/3600, errors, label="Calibration RMSE")
    ax.axvline(BASELINE_TAU/3600, linestyle="--", label="Baseline (house physics)")
    ax.axvline(tau/3600, linestyle="--", label="Calibrated")
    ax.set(xlabel="Thermal time constant (hours)", ylabel="RMSE (F)",
           title="Lesson 01 house: 1R1C time constant identification")
    ax.grid(alpha=.3)
    ax.legend()
    fig.tight_layout()
    fig.savefig(RESULTS/"calibration_objective.png", dpi=150)
    plt.close(fig)
    print(f"Optimal tau: {tau:.3f} s ({tau/3600:.3f} h)")
    for name, value in scores.items():
        print(f"{name}: {value}")


if __name__ == "__main__":
    main()
