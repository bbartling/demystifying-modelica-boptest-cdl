# open-building-twin

Open **building digital twin** around a generic **EnergyPlus 26.1** simulation service: HTTP API, Docker image, React 3D viewer, and agent-oriented CLI. Control logic (CDL, BACnet, schedulers) runs **outside** the container on an edge device, in another service, or via `POST /api/runs/{id}/inputs`.

| Start here | Path |
| --- | --- |
| Runbook and API | [`energyplus-twin/README.md`](energyplus-twin/README.md) |
| **AI / automation agents** | [`energyplus-twin/AGENTS.md`](energyplus-twin/AGENTS.md) — `GET /api/agent` on a running server |
| 3D viewer source | [`energyplus-twin/viewer/`](energyplus-twin/viewer/) |
| Course (Lessons 0–13, pointers) | [`demystifying-modelica-boptest-cdl/README.md`](demystifying-modelica-boptest-cdl/README.md) |

## Quick start

```bash
docker compose -f energyplus-twin/docker-compose.yml up --build
# health + viewer
curl -s http://127.0.0.1:5010/health | jq .
open http://127.0.0.1:5010/viewer/   # or browse to that URL

# agent bootstrap document (same JSON the server serves at /api/agent)
cd energyplus-twin && python -m twin_server.cli bootstrap --url http://127.0.0.1:5010

# smoke test (one fast day at 60 s steps)
python energyplus-twin/examples/smoke.py http://127.0.0.1:5010
```

## Prerequisites

Python 3.10+, Docker (for the twin image), Node.js (viewer build and Lesson 4+ JS tests). Course lessons may also need EnergyPlus 26.1, OpenModelica, BOPTEST, or Normal Framework — see the [course README](demystifying-modelica-boptest-cdl/README.md).

## Develop and test

```bash
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
cd energyplus-twin/viewer && npm ci && npm test && npm run build
python demystifying-modelica-boptest-cdl/run_all.py --list    # course lessons
python run_all.py --dry-run                                     # wrapper to course runner
```

Environment variables (container): `TWIN_STEP_SECONDS` (default `600`), `TWIN_API_KEY` (optional Bearer auth), `TWIN_MAX_RUNS`, `ENERGYPLUS_DIR`.

## Layout

| Directory | Purpose |
| --- | --- |
| [`energyplus-twin/`](energyplus-twin/) | Application: `twin_server/`, `viewer/`, `model/house.idf`, `model/io_map.json`, Docker |
| [`demystifying-modelica-boptest-cdl/`](demystifying-modelica-boptest-cdl/) | Original course: lessons, paper, `run_all.py` |
| [`tests/`](tests/) | Unit tests for app and course |

Chicago TMY3 weather ships inside the EnergyPlus layer of the Docker image. The default IDF is the Lesson 0 calibrated little house; agents can validate, apply, compare, and revert edits via `/api/model/*` (see AGENTS.md).

License: [LICENSE](LICENSE)