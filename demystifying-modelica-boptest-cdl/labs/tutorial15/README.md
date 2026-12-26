# Lesson 15 — Modelica house model and CDL at the edge

[Course home](../../README.md) | [Previous: Lesson 14](../tutorial14/README.md) | [Root twin app](../../../energyplus-twin/README.md)

**Goal:** Build a staged **Modelica** `LittleHouse` that ends in a **Buildings library** envelope, compare it to **EnergyPlus**, and run **ASHRAE 231 CDL** on the **IoT edge** (Python thermostat, 10-minute steps; no FMU required).

## Architecture

```mermaid
flowchart TB
  subgraph edge["IoT edge"]
    CDL["External CDL controller\n(zone temp in, heat/cool out)"]
  end
  subgraph sim["Simulation engines (same weather + house.json)"]
    EP["EnergyPlus\nheat-pump IDF"]
    MO["Modelica Stage06\nBuildings RC + solar/IR + moisture + metered HVAC"]
  end
  subgraph gl14["Guideline 14 (synthetic bills only)"]
    B["Train months NMBE / CV(RMSE)"]
    H["Hold-out month kWh check"]
  end
  EP <-->|"zone temp / heat flows"| CDL
  MO <-->|"same schedule / I/O"| CDL
  EP --> gl14
  MO --> gl14
```

- **CDL** reads **zone temperature from the simulator** and returns **heat/cool commands** every **600 s** (Lesson 2 band, same as `thermostat_core.js`).
- **Guideline 14** scores **both** engines against **synthetic** monthly electricity generated in this lesson (`generate_synthetic_reference.py`), with a **held-out December** bill.
- Stages **01–04** stay **explicit RC** teaching models; **Stage 06** uses **LBNL Buildings** components (`ReducedOrder.RC.ThreeElements`, `VDI6007`, `DiffusePerez` / `DirectTilted`, infiltration, **moisture** via `use_moisture_balance`, and **compressor electricity** `Pele` with a Carnot-shaped COP). A separate smoke step runs `Buildings.Fluid.HeatPumps.Examples.Carnot_y`.

## Stages

| Stage | Content |
| --- | --- |
| 01–04 | Lumped RC introduction (unchanged) |
| 05 | Ideal limits + `Stage05_CDLStandalone` (CDL wired in Modelica for smoke) |
| 06 | Detailed Buildings plant, free float, external schedule replay, **Modelica-only** finale |

## Prerequisites

- OpenModelica **1.26+** with **Buildings 13.0.1** (`labs/tutorial02/install.mos`)
- EnergyPlus **26.1** + Chicago EPW from `labs/house.json`
- Python **3.10+** (repo `.venv`)

## Run

From `demystifying-modelica-boptest-cdl/`:

```bash
python labs/tutorial15/run_all.py
```

CI without EnergyPlus/OpenModelica: set `LESSON15_CI_SKIP=1` (optional skip only).

Optional faster GL14 Modelica path: `LESSON15_FAST_CALIBRATION=1` (January integral scaled to train months).

## Scripts

| Script | Role |
| --- | --- |
| `derive_parameters.py` | `house.json` + EPW → `LittleHouse/Data.mo` |
| `generate_synthetic_reference.py` | Synthetic train/holdout monthly bills |
| `calibrate_synthetic.py` | GL14 before/after for EP + Modelica |
| `compare_freefloat.py` | 3-day free float: EP vs `Stage06_DetailedFreeFloat` |
| `cdl_cosim.py` | External CDL + EP (Lesson 3 python controller) + detailed replay |
| `make_plots.py` | `results/images/*.png` |

Default deployment path remains [`energyplus-twin`](../../../energyplus-twin/) (Lesson 14); this lesson does not modify it.