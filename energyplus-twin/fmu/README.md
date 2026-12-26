# Controller FMU (Lesson 14 compose profile)

[Lesson 14](../README.md) · [Lesson 2 FMU guide](../../demystifying-modelica-boptest-cdl/labs/tutorial02/FMU.md)

The repository does **not** ship `controller.fmu`. Build it once from the Lesson 2 CDL thermostat, copy it here, then start the optional compose profile.

## Where the FMU runs

| Piece | Host |
| --- | --- |
| EnergyPlus house + Chicago EPW | `twin` service (port 5010) |
| `controller.fmu` + FMPy | `controller-fmu` service (compose profile `fmu`) |
| CDL on Normal Framework | `eplus-twin` hook on the edge device (not this FMU) |

Lesson 3 **co-simulates** FMU + EnergyPlus in one Python loop. Lesson 14 keeps EnergyPlus on the twin host and treats the FMU container like any other HTTP client.

## Platform notes (read this first)

OpenModelica on Windows typically exports **win64** FMU binaries. Those run with FMPy on Windows but **fail inside the Linux `controller-fmu` container**. For Docker on Linux you need an FMU built on Linux (same `export_fmu.py` flow on a Linux host with OpenModelica), or skip compose and drive the twin from Windows (below).

`controller_service.py --backend fmu` on your PC creates a twin run with `controller_id: fmu_native` and `clock_mode: external`. The compose `controller-fmu` service sets `CONTROLLER_COMPOSE=1` and uses `fmu_compose` instead. Batch or realtime runs with either FMU id are rejected (no in-server FMU).

## 1. Build the FMU (Windows)

From the repository root, after [course setup](../../demystifying-modelica-boptest-cdl/README.md#quick-start-windows) and `omc demystifying-modelica-boptest-cdl/labs/tutorial02/install.mos`:

~~~powershell
.\.venv\Scripts\python.exe demystifying-modelica-boptest-cdl\labs\tutorial02\export_fmu.py
copy demystifying-modelica-boptest-cdl\labs\tutorial02\build\HeatingThermostat.fmu energyplus-twin\fmu\controller.fmu
.\.venv\Scripts\pip.exe install FMPy
.\.venv\Scripts\python.exe energyplus-twin\controller\controller_service.py --run --backend fmu `
  --fmu energyplus-twin\fmu\controller.fmu --url http://127.0.0.1:5010 --minutes 1440
~~~

The final line prints `twin controller_id fmu_native` on the host (or `fmu_compose` inside the compose container). OpenModelica writes `demystifying-modelica-boptest-cdl/labs/tutorial02/build/HeatingThermostat.fmu` (gitignored). The export needs **co-simulation** (`fmuType="cs"`); see [FMU.md](../../demystifying-modelica-boptest-cdl/labs/tutorial02/FMU.md).

## 2. Build the FMU (Linux / macOS)

~~~bash
python3 demystifying-modelica-boptest-cdl/labs/tutorial02/export_fmu.py
cp demystifying-modelica-boptest-cdl/labs/tutorial02/build/HeatingThermostat.fmu energyplus-twin/fmu/controller.fmu
~~~

Use this binary for the compose profile below.

## 3. Run twin + FMU controller (Linux FMU only)

~~~bash
cd energyplus-twin
docker compose --profile fmu up --build
~~~

Docker mounts this folder read-only at `/fmu/controller.fmu`. The sidecar creates the twin run, steps with FMPy, and calls `POST /api/runs/{id}/advance` the same way as [`examples/cdl_controller.py`](../examples/cdl_controller.py).

Inspect active runs and controller metadata:

~~~bash
curl -s http://127.0.0.1:5010/api/demo | jq '.controllers[] | select(.id|test("fmu"))'
~~~

## FMU interface (must match)

| Direction | Name | Unit / type |
| --- | --- | --- |
| Input | `TSetHeat` or `TSet` | K |
| Input | `TSetCool` | K |
| Input | `TRoom` | K |
| Output | `heating` | Boolean |
| Output | `cooling` | Boolean |

[`controller_service.py`](../controller/controller_service.py) (`--backend fmu`) and the compose image use the same port map as Lesson 2.

## Without Docker (Windows-friendly)

~~~bash
# Terminal 1 — twin server
cd energyplus-twin && docker compose up --build twin

# Terminal 2 — FMU controller against the twin (Windows venv + win64 FMU)
pip install FMPy
python energyplus-twin/controller/controller_service.py --run --backend fmu \
  --fmu energyplus-twin/fmu/controller.fmu --url http://127.0.0.1:5010 --minutes 60
~~~