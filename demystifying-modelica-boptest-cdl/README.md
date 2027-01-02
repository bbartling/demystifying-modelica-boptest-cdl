# Modelica and CDL course

Video series: [Talk Shop With Ben](https://www.youtube.com/@TalkShopWithBen).

The **maintained EnergyPlus digital twin application** lives at the repository root: [`energyplus-twin/`](../energyplus-twin/README.md) and [`energyplus-twin/AGENTS.md`](../energyplus-twin/AGENTS.md). [`Lesson 14`](labs/tutorial14/README.md) is the hands-on path from actuator evidence to that service.

## Recommended path toward the twin app

```mermaid
flowchart LR
  L0[0 calibrate] --> L1[1 geometry]
  L1 --> L2[2 CDL / FMU]
  L2 --> L8[8 actuators blast]
  L8 --> L14[14 Docker twin]
  L14 --> L10[10 Edge app]
```

Lessons 3–7 deepen CDL deploy and FMU memory. Lesson 10 is the edge app for Normal Framework, in a repository of its own. Numbers 5, 9, 12 and 13 are not used any more.

## Lessons (index)

| Lesson | Topic |
| --- | --- |
| [0](labs/tutorial00/README.md) | Synthetic Guideline 14 bill fit |
| [1](labs/tutorial01/README.md) | OpenStudio house |
| [2](labs/tutorial02/README.md) | **CDL basics and FMU** |
| [3](labs/tutorial03/README.md) | CDL FMU drives EnergyPlus |
| [4](labs/tutorial04/README.md) | CDL → pybog / NF hook |
| [6](labs/tutorial06/README.md) | Generated code walkthrough |
| [7](labs/tutorial07/README.md) | Two FMU instances |
| [8](labs/tutorial08/README.md) | **`set_actuator` / `get_actuator` blast** → leads to the root twin |
| [10](labs/tutorial10/README.md) | The edge app for Normal Framework |
| [11](labs/tutorial11/README.md) | EnergyPlus BAS points matrices |
| [14](labs/tutorial14/README.md) | **Docker twin:** realtime steps, external control, agent IDF workspace |
| [15](labs/tutorial15/README.md) | **Modelica house** staged vs EnergyPlus (Lesson 1 geometry); external CDL; Guideline 14 |

Follow **0 → 1 → 2 → 8 → 14** for the EnergyPlus container. Add **15** when an agent should own a parallel Modelica building model. Add **10** to run the thermostat on an edge device.

## Prerequisites

Python 3.10+, EnergyPlus 26.1 where a lesson needs it, OpenModelica + Buildings 13.0.1 for Lesson 2, Docker for the root [`energyplus-twin`](../energyplus-twin/README.md) service. See each lesson README for the full tool list.

## Quick start (Windows)

From the repository root after `python -m venv .venv` and `pip install -r requirements.txt`:

```powershell
.\.venv\Scripts\python.exe run_all.py --smoke
```

## Run lessons

```bash
python run_all.py --smoke          # from this directory
python ../run_all.py --dry-run     # from repository root (wrapper)
python run_all.py --verify         # unittest + viewer tests (+ twin smoke if :5010 is up)
```

Shared house inputs: [`labs/house.json`](labs/house.json). Prerequisites match the root [README](../README.md#test); EnergyPlus 26.1, OpenModelica, Docker, and Normal Framework are only required for the lessons that use them.