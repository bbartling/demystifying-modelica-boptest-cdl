# Lesson 15 — Modelica house model and CDL at the edge

[Course home](../../README.md) | [Previous: Lesson 14](../tutorial14/README.md) | [Root twin app](../../../energyplus-twin/README.md)

**Goal:** Build a staged **Modelica** `LittleHouse` that ends in **`Buildings.ThermalZones.Detailed.MixedAir`**, compare it to **EnergyPlus**, and run **ASHRAE 231 CDL** on the **IoT edge** (Lesson 2 **`Reals.Hysteresis`** thermostat in **`cdl_edge.py`** + **`edge_cdl.js`** @ **60 s**; Modelica edge via **FMPy** + exported **`Stage06_EdgeFMU.fmu`**).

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
  CDL <-->|"60 s"| EP
  CDL <-->|"60 s"| MO
  BUILD --> EP
  BUILD --> MO
  EP --> CAL
  MO --> CAL
```

- **CDL** reads **zone temperature from each simulator** and sends **heat/cool Booleans** every **60 s**. The law matches Lesson 2 **`HeatingThermostat.mo`**: two **`Buildings.Controls.OBC.CDL.Reals.Hysteresis`** blocks (±**0.5 K** on heating and cooling error).
- **Closed-loop drivers (both engines):** Lesson 3 EnergyPlus co-sim (**`--controller cdl_edge`**, no FMU) and the Modelica **FMPy** edge both call the same Python **`cdl_edge.py`** each **60 s** (zone temp in → Booleans out). **`edge_cdl.js`** is the **equivalent JavaScript** for a Normal Framework hook on the IoT edge; `tests/test_lesson15_cdl_parity.py` checks Python ↔ Lesson 2 `cdl_step` ↔ Node **`edge_cdl.js`**. Python drives **`LittleHouse.Stage06_EdgeFMU`** (`build/Stage06_EdgeFMU.fmu`, FMI 2.0 co-simulation): **`--fmiFlags=s:euler`** (Windows 1.26.3 cannot tear down CVODE FMUs safely), **10 s** internal physics substeps per CDL interval, **no OpenModelica init-file restarts**. Validation audits **issued vs applied** heat/cool (`results/cdl_edge_commands.json`, zero tolerance), limits step-to-step temperature swings vs EP, checks **20–24 °C** comfort, and requires **EP vs edge** RMSE ≤ **2 °C** (12 h CI and 72 h default). **`fmu_native_check.py`** compares HVAC-off FMU output to native **`Stage06_EdgeIdle`**. Guideline 14 targets are **EnergyPlus self-consistency** on **synthetic** monthly electricity (`synthetic_manifest.json`); calibration grids omit truth ACH/lights. December is an **independent hold-out month** on that synthetic reference, not site data.
- **72 h January CDL** uses Chicago January weather where outdoor temperature is **mostly below the heat-pump compressor lockout (2 °C outdoor)**, so **EnergyPlus room heat in that window is mainly backup resistance heat**, not DX compressor delivery (**~101 kWh** room / **~0.3 kWh** compressor / **~105 kWh** backup typical). Modelica Stage06 applies **`Data.qHeatCap_W` (5500 W DX nameplate)** when heat is on—ideal MixedAir delivery, not EnergyPlus PTHP staging curves. Zone-temperature CDL tests the **control path**; kWh can still diverge.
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
- Python **3.10+** (repo `.venv`, includes **`fmpy`**)
- After changing `Stage06_EdgeFMU.mo` / plant: **`python export_edge_fmu.py --force`** (Euler co-simulation flags)

## Run

From `demystifying-modelica-boptest-cdl/`:

```bash
python labs/tutorial15/run_all.py
```

Optional: `LESSON15_CI_SKIP=1` skips the lesson when `omc` is missing (CI only).  
**Default calibration is fast** (~90-day Modelica runs, sparse `variableFilter`, **2×2** EnergyPlus grid and **2×2** Modelica `ua`/`gain` grid). Set **`LESSON15_FULL_CALIBRATION=1`** for the full annual 7×7 Modelica grid (long run).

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
| `export_edge_fmu.py` | Build `build/Stage06_EdgeFMU.fmu` (Euler integrator flags) |
| `edge_fmu_loop.py` | FMPy edge co-simulation driver |
| `edge_cdl.js` | NF hook CDL twin of `cdl_edge.py` |
| `fmu_native_check.py` | FMU idle vs native `Stage06_EdgeIdle` + teardown smoke |
| `cdl_cosim.py` | EP and Modelica closed-loop CDL @ 60 s |
| `validation.py` | Fail-loud checks on `results/*.json` |
| `make_plots.py` | `results/images/*.png` |

The twin viewer **Models** tab reads the bundled **`Stage06_Plant.mo`** (MixedAir) synced from this lesson. Default deployment remains [`energyplus-twin`](../../../energyplus-twin/) (Lesson 14).