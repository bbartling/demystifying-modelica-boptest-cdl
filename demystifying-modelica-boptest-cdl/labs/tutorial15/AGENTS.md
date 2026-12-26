# Lesson 15 — Agent instructions

Repeat this workflow when asked to build or refresh a **Modelica building model** beside the course EnergyPlus house.

## Roles (do not blur them)

| Piece | Runs where | Your job |
| --- | --- | --- |
| CDL thermostat | IoT edge (FMU, NF hook, or HTTP client) | Wire I/O only; do not move CDL inside EnergyPlus or Modelica |
| EnergyPlus IDF | Twin host / batch | Leave `energyplus-twin/` as default app; read actuators from Lesson 8/11 |
| Modelica `LittleHouse` | Workstation / CI | Build, compare, tune stages |
| Guideline 14 | Offline scorecard | Use **synthetic** Lesson 0 bills unless the human supplies real CSVs; label the data |

## Steps

1. **Extract** — `python labs/tutorial15/extract_house.py` and read `results/house_extract.json`. Cross-check `labs/house.json` and `energyplus-twin/model/house.idf` snippets.
2. **Parameters** — `python labs/tutorial15/derive_parameters.py` then diff `LittleHouse/Data.mo`.
3. **Staged models** — extend `LittleHouse/Stage01…05` before jumping to full `Buildings.ThermalZones.Detailed`. Map each EP heat balance term to a stage (see lesson README).
4. **Free float** — `ENERGYPLUS_DIR=… python labs/tutorial15/compare_freefloat.py`; store `results/freefloat_compare.json`; improve RC parameters until RMSE is acceptable.
5. **Closed loop** — same CDL I/O as Lesson 2: simulate `LittleHouse.Stage05_CDLStandalone` or co-sim FMU against EnergyPlus (Lesson 3) / twin API (Lesson 14).
6. **Calibration** — if `labs/tutorial00/results/utility_bills.csv` exists, run `calibrate_synthetic.py` and state clearly that bills are **synthetic**. Never fabricate NMBE/CV(RMSE) if runs are missing.
7. **Standard 140** — cite only when comparing engines on published cases; optional follow-up, not part of the default runner.

## Commands (Linux/macOS/Windows)

```bash
omc labs/tutorial02/install.mos
python labs/tutorial15/run_all.py
```

Without `omc` or EnergyPlus, set `LESSON15_CI_SKIP=1` so `run_all.py` exits 0 (CI only).

## Evidence to return

- OpenModelica `LOG_SUCCESS` lines from `run_all.py`
- `freefloat_compare.json` temperature RMSE
- Optional `calibration_synthetic.json` with `data_label: SYNTHETIC`
- One sentence on what still differs (heat pump physics, moisture, solar detail)