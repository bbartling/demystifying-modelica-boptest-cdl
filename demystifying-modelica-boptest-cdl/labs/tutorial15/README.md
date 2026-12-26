# Lesson 15 — Modelica house model and CDL at the edge

[Course home](../../README.md) | [Previous: Lesson 14](../tutorial14/README.md) | [Root twin app](../../../energyplus-twin/README.md)

**Goal:** An AI agent (or you) builds a staged **Modelica** model of the same little house as Lessons 0–14, compares it to **EnergyPlus**, and keeps **ASHRAE 231 CDL** on the **IoT edge**—not inside either simulation kernel.

## Architecture (one picture)

```mermaid
flowchart LR
  subgraph edge["IoT edge"]
    CDL["CDL controller\n(ASHRAE 231P thermostat)"]
  end
  subgraph sim["Building simulation (pick one)"]
    EP["EnergyPlus\n(heat pump IDF)"]
    MO["Modelica LittleHouse\n(staged RC model)"]
  end
  subgraph agent["AI agent (building model only)"]
    A["Extract IDF / house.json → tune stages"]
  end
  CDL -->|"TRoom, Tset → heat/cool every 10 min"| EP
  CDL -->|"same I/O"| MO
  A --> MO
  A -.->|"Guideline 14 check vs bills"| EP
```

- **CDL** reads zone temperature and writes heating/cooling commands (default 10-minute steps in production; Lesson 3/14 patterns).
- **EnergyPlus** and **Modelica** share the same *semantic* I/O; only one runs at a time. On site, the edge would drive real BACnet points instead.
- **Guideline 14** is only the **monthly energy** calibration check against measured (here: **synthetic**) bills. It does not prove every heat-balance term is correct.
- **ASHRAE Standard 140** is mentioned when you need cross-engine analytical cases—not as a substitute for site data.

## EnergyPlus heat balance → Modelica stages

| Engineering Reference term | Lesson 15 stage |
| --- | --- |
| Conduction + envelope UA | `Stage01_LumpedFreeFloat`, `Stage02_WallCapacitance` |
| Thermal mass | `Stage02` wall node |
| Infiltration | `Stage03_InfiltrationGains` |
| Internal gains | `Stage03` |
| Solar / glazing | `Stage04_SolarWindow` (average transmitted) |
| HVAC / heat pump | EnergyPlus PTHP in IDF; `Stage05_IdealHVAC` ideal limits on Boolean commands |
| Moisture | Not modeled here (EnergyPlus can) |

Staged sources live under [`LittleHouse/`](LittleHouse/). Parameters are generated from [`labs/house.json`](../house.json) into `LittleHouse/Data.mo` (includes a 72-hour Chicago EPW outdoor slice).

Later stages can swap RC equations for `Buildings.HeatTransfer`, `Buildings.ThermalZones`, and `Buildings.Fluid` components—the README in each `.mo` file notes the target library class.

## Prerequisites

- OpenModelica + **Buildings 13.0.1** (`omc demystifying-modelica-boptest-cdl/labs/tutorial02/install.mos`)
- EnergyPlus **26.1** with Chicago EPW (`ENERGYPLUS_DIR`) for the compare step
- Lesson 0 **synthetic** bills if you want the Guideline 14 sidecar JSON

## Run

From `demystifying-modelica-boptest-cdl/`:

```bash
python labs/tutorial15/run_all.py
```

**Expected:** `PASS: Lesson 15 complete` (or `SKIP` lines when EnergyPlus or Lesson 0 artifacts are missing).

Verified on this repo (Linux, OpenModelica 1.28, EnergyPlus 26.1): Stage01/03/05 and `Stage05_CDLStandalone` simulate; a 3-day free-float compare printed **RMSE ≈ 5–6 °C** between lumped Modelica and EnergyPlus—an honest gap that tuning should shrink.

## Agent playbook ([`AGENTS.md`](AGENTS.md))

1. `extract_house.py` → `results/house_extract.json`
2. `derive_parameters.py` → `LittleHouse/Data.mo`
3. Simulate stages; compare `compare_freefloat.py` after IDF extract
4. Run CDL co-sim: `Stage05_CDLStandalone.mo` or Lesson 2 FMU + HTTP edge (Lesson 14)
5. Report **synthetic** Guideline 14 only when Lesson 0 bills exist; never invent NMBE/CV(RMSE)
6. Optional: one-parameter `ua` search (`calibrate_synthetic.py` documents the limit)

## Files

| Script | Purpose |
| --- | --- |
| `derive_parameters.py` | `house.json` + EPW → `LittleHouse/Data.mo` |
| `extract_house.py` | Agent-oriented house + IDF snippet JSON |
| `omc_util.py` | OpenModelica compile/simulate helper |
| `compare_freefloat.py` | 3-day EP vs Modelica temperatures |
| `calibrate_synthetic.py` | Labels GL14 on **synthetic** Lesson 0 data |

The root [`energyplus-twin`](../../../energyplus-twin/) app stays the default deployment path (Lesson 14); this lesson does not change it.