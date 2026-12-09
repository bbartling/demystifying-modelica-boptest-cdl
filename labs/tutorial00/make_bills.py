"""Build 12 synthetic monthly bills from a hidden 'true' EnergyPlus model.

These bills are made-up example data. They are not a real building and not
real utility data. The true model changes infiltration and lighting, then
small Gaussian noise (fixed seed) is applied to each month.
"""
from pathlib import Path

import numpy as np

from make_idf import TRUTH_ACH, TRUTH_LIGHTS_W_M2
from run_energyplus import simulate

ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "results"
SEED = 14
NOISE_FRACTION = 0.02


def main():
    RESULTS.mkdir(parents=True, exist_ok=True)
    truth = simulate("truth", TRUTH_ACH, TRUTH_LIGHTS_W_M2)
    truth.to_csv(RESULTS / "truth_monthly.csv", index=False)
    rng = np.random.default_rng(SEED)
    electric_noise = rng.normal(0.0, NOISE_FRACTION, size=12)
    gas_noise = rng.normal(0.0, NOISE_FRACTION, size=12)
    bills = truth[["month"]].copy()
    bills["electricity_kwh"] = np.maximum(truth["electricity_kwh"].to_numpy() * (1.0 + electric_noise), 0.0)
    bills["gas_therms"] = np.maximum(truth["gas_therms"].to_numpy() * (1.0 + gas_noise), 0.0)
    bills.to_csv(RESULTS / "utility_bills.csv", index=False)
    print("SYNTHETIC example bills, not real utility data.")
    print(f"Truth model: {TRUTH_ACH} ACH, {TRUTH_LIGHTS_W_M2} W/m2 lights. Seed {SEED}.")
    print(f"Wrote {RESULTS / 'utility_bills.csv'}")


if __name__ == "__main__":
    main()
