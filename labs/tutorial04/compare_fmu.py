"""Compare the generated JavaScript and the compiled thermostat on identical inputs."""
from __future__ import annotations

import json
import subprocess
import sys
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tutorial02"))
from try_fmu import EXPERIMENT, exercise  # noqa: E402
from run_cosim import FMU_PATH, make_controller  # noqa: E402
from export_fmu import MODEL  # noqa: E402

# The same process and module must handle every sample to preserve hysteresis.
REPLAY = """
const hook = require(process.argv[1]);
const points = JSON.parse(require('fs').readFileSync(0, 'utf8'));
hook.resetHvac();
const results = points.map(([heat, cool, room]) => {
  const {heating, cooling} = hook.stepHvac(heat, cool, room);
  return [heating, cooling];
});
process.stdout.write(JSON.stringify(results));
"""


def compare_hook(hook: Path):
    points = [row[:3] for row in EXPERIMENT]
    # Touch both edges in both states, then move beyond the release thresholds.
    points.extend((21, 24, t) for t in (20.5, 20, 21.5, 22, 24.5, 25, 23.5, 23))
    if FMU_PATH.is_file() and FMU_PATH.stat().st_mtime_ns < MODEL.stat().st_mtime_ns:
        raise SystemExit("The thermostat source is newer than the FMU. Run Lesson 2 again.")
    controller, _ = make_controller(FMU_PATH, dt=600, mode="fmu")
    with closing(controller):
        reference = exercise(controller, points)
    result = subprocess.run(["node", "-e", REPLAY, str(hook.resolve())],
                            input=json.dumps(points), text=True, stdout=subprocess.PIPE, check=True)
    actual = json.loads(result.stdout)
    if len(actual) != len(reference):
        raise SystemExit("The JS hook returned a different number of samples.")
    for i, ((heat, cool), pair) in enumerate(zip(reference, actual), start=1):
        if not isinstance(pair, list) or len(pair) != 2 or pair[0] is not heat or pair[1] is not cool:
            raise SystemExit(f"Step {i} at {points[i-1]} C: FMU {(heat, cool)}, JS {pair}")
    print(f"PASS: generated JS matched both FMU calls on {len(points)} samples in Node.")
    print("Scope: scripted inputs only. No Niagara or Normal Framework runtime was exercised.")
