# Lesson 15 — Modelica house model and CDL at the edge

[Course home](../../README.md) | [Previous: Lesson 14](../tutorial14/README.md) | [Root twin app](../../../energyplus-twin/README.md)

**Goal:** Build a staged **Modelica** `LittleHouse` that ends in **`Buildings.ThermalZones.Detailed.MixedAir`**, compare it to **EnergyPlus**, and run **ASHRAE 231 CDL** on the **IoT edge** (Python thermostat, 10-minute steps; no FMU required).

## Architecture

```mermaid
flowchart LR
  subgraph edge["IoT edge"]
    CDL["External CDL\n(zone temp → heat/cool)"]
  end
  subgraph sim["Building simulation (one at a time)"]
    EP["EnergyPlus\ncourse house IDF"]
    MO["Modelica Stage06\nBuildings MixedAir"]
  end
  subgraph agent["Agent workflow"]
    BUILD["Build / compare / tune"]
  end
  subgraph gl14["Guideline 14 (synthetic bills)"]
    CAL["NMBE & CV(RMSE)\n+ hold-out month"]
  end
  CDL <-->|"600 s"| EP
  CDL <-->|"600 s"| MO
  BUILD --> EP
  BUILD --> MO
  EP --> CAL
  MO --> CAL
```

- **CDL** reads **zone temperature from the simulator** and sends **heat/cool commands** every **600 s** (Lesson 2 band).
- **EnergyPlus** closed loop uses Lesson 3 `cdl_edge` (**`--controller cdl_edge`**, no FMU). The **same** Python `cdl_edge.py` runs on the **IoT edge** against **`Stage06_CosimStep`**: each 600 s window reads **that run’s** zone temperature, applies heat/cool overrides, and carries wall state forward with OpenModelica **`-iif`** (protected `.mat` between steps). **Modelica — in-plant** (`Stage06_ModelicaOnly` + `HeatingThermostat`) is reported separately; acceptance is **EP vs edge closed loop** (≤ **6 °C** RMSE). Guideline 14 targets are **EnergyPlus self-consistency** on **synthetic** monthly electricity (`synthetic_manifest.json`); calibration grids omit truth ACH/lights. December is an **independent hold-out month** on that synthetic reference, not site data.
- **72 h January CDL** is mostly below the **2 °C** compressor lockout (cold Chicago TMY): backup/resistance heat carries most delivery (**~101 kWh** room meter, **~0.3 kWh** compressor, **~105 kWh** backup in a typical run) while Modelica Stage06 uses an **ideal 9000 W** heater when heat is on—not the full EnergyPlus PTHP physics. Treat large kWh gaps as plant mismatch; zone-temperature CDL checks the **control path**.
- **Guideline 14** scores **both** engines against **synthetic** monthly electricity (`generate_synthetic_reference.py`), with **December** held out. Default monthly thresholds: **|NMBE| ≤ 10 %**, **CV(RMSE) ≤ 30 %** (ASHRAE Guideline 14 Table B-1, monthly electric).
- **ASHRAE Standard 140** is only for published test cases when you doubt the *engine*; it does not replace site calibration.

### EnergyPlus heat balance map (Engineering Reference)

| Term | Stages | Modelica Stage06 |
| --- | --- | --- |
| Multilayer conduction | 02–04 RC | MixedAir opaque constructions |
| Thermal capacitance | 02 RC | Wall/roof/floor layer states |
| Convection (int/ext) | 02–04 | MixedAir + weather bus |
| Solar + IR radiation | 04 RC, 06 | `weaBus`, window glazing, `linearizeRadiation` |
| South window | 04 | `datConExtWin` on full south wall; overall U ≈ 2.8 W/m²·K from `house.json` |
| North door | 04 | Opaque `datConExt` (not glazing; `tauSol=0` breaks Modelica init) |
| Slab to ground | — | EP `Site:GroundTemperature:BuildingSurface`; Modelica `roo.surf_conBou` + prescribed ground |
| Infiltration | 03 | Prescribed ACH-style air heat exchange |
| Internal gains | 03–05 | `qGai_flow` (conv/rad/latent split) |
| Heat pump / HVAC | 05 ideal | Ideal limits + metered `PeleFacility` |

## Stages

| Stage | Content |
| --- | --- |
| 01–04 | Explicit lumped RC (teaching) |
| 05 | Ideal limits + `Stage05_CDLStandalone` |
| 06 | **`Buildings.ThermalZones.Detailed.MixedAir`**, free float, Guideline 14, CDL closed loop, **Modelica-only** finale |

## Prerequisites

- OpenModelica **1.26+** with **Buildings 13.0.1** (`labs/tutorial02/install.mos`)
- EnergyPlus **26.1** + Chicago EPW (`labs/house.json` or `ENERGYPLUS_DIR`)
- Python **3.10+** (repo `.venv`)

## Run

From `demystifying-modelica-boptest-cdl/`:

```bash
python labs/tutorial15/run_all.py
```

Optional: `LESSON15_CI_SKIP=1` skips the lesson when `omc` is missing (CI only).  
`LESSON15_FAST_CALIBRATION=1` uses 2 Modelica output samples per day and a 120-day window for smoke runs; omit it (or set `0`) for a full annual calibration.

## Scripts

| Script | Role |
| --- | --- |
| `derive_parameters.py` | `house.json` → `LittleHouse/Data.mo` |
| `canonical_house_idf.py` / `house_idf.py` | One **ZONE ONE** IDF from `house.json` (south window, north door, PTHP); **no OpenStudio** |
| `sync_viewer_sources.py` | Copy `Stage06_Plant.mo` (only) into `energyplus-twin/data/sources/` for the Models tab |
| `ep_annual.py` | Annual EP runs and December zone series for GL14 |
| `generate_synthetic_reference.py` | Synthetic train/holdout monthly bills |
| `calibrate_synthetic.py` | GL14 before/after for EP + Modelica |
| `compare_freefloat.py` | 3-day free float: EP vs `Stage06_DetailedFreeFloat` |
| `cdl_cosim.py` | EP and Modelica closed-loop CDL @ 600 s |
| `validation.py` | Fail-loud checks on `results/*.json` |
| `make_plots.py` | `results/images/*.png` |

The twin viewer **Models** tab reads the bundled **`Stage06_Plant.mo`** (MixedAir) synced from this lesson. Default deployment remains [`energyplus-twin`](../../../energyplus-twin/) (Lesson 14).