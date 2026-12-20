"""Offline replay only. No network connections or BAS writes."""
import argparse
import csv
import json
import math
import subprocess
import sys
from contextlib import closing
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
HOOK = HERE.parent / "tutorial04" / "normal_hook.js"
JS = """
const hook = require(process.argv[1]);
const points = JSON.parse(require("fs").readFileSync(0, "utf8"));
hook.resetHvac(false, false);
const calls = points.map(p => {
  const { heating, cooling } = hook.stepHvac(...p);
  return [Number(heating), Number(cooling)];
});
process.stdout.write(JSON.stringify(calls));
"""


def evaluate(rows, fmu=False):
    if not rows:
        raise ValueError("Empty trend")
    inputs, errors, observed = [], [], []
    last = None
    for row in rows:
        stamp = datetime.fromisoformat(row["start"].replace("Z", "+00:00"))
        if stamp.utcoffset() is None or (last and stamp.timestamp() - last.timestamp() != 600):
            raise ValueError("Require ordered, contiguous 10-minute samples with UTC offsets")
        last = stamp
        heat, cool, room, actual, predicted = [
            float(row[k]) for k in ("heat_sp", "cool_sp", "room_start", "room_end", "twin_end")
        ]
        if not all(map(math.isfinite, (heat, cool, room, actual, predicted))) or heat >= cool:
            raise ValueError("Check sensor quality and setpoint order")
        calls = [int(row["field_heat"]), int(row["field_cool"])]
        if calls not in ([0, 0], [1, 0], [0, 1]):
            raise ValueError("Expected mutually exclusive thermostat calls")
        inputs.append([heat, cool, room])
        observed.append(calls)
        errors.append(predicted - actual)
    replay = subprocess.run(["node", "-e", JS, str(HOOK)], input=json.dumps(inputs),
                            capture_output=True, text=True, check=True)
    calls = json.loads(replay.stdout)
    if len(calls) != len(rows):
        raise RuntimeError("Incomplete JS replay")
    if fmu:
        sys.path.insert(0, str(HERE.parent / "tutorial03"))
        from cosim_lib import FMU_PATH, make_controller
        controller, _ = make_controller(FMU_PATH, 600, mode="fmu")
        with closing(controller):
            for i, point in enumerate(inputs):
                if list(controller.advance(*point)) != calls[i]:
                    raise RuntimeError(f"CDL and JS disagree at {rows[i]['start']}")
        print(f"CDL FMU and JS agreed on {len(rows)} samples")
    return [(row["start"], *call, int(call != field), err)
            for row, call, field, err in zip(rows, calls, observed, errors)]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("trend", type=Path, nargs="?", default=HERE / "synthetic.csv")
    parser.add_argument("--fmu", action="store_true")
    args = parser.parse_args()
    print("Input:", args.trend, "(offline replay)")
    with args.trend.open(encoding="utf-8-sig", newline="") as f:
        results = evaluate(list(csv.DictReader(f)), args.fmu)
    out = HERE / "results" / "shadow.csv"
    out.parent.mkdir(exist_ok=True)
    with out.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["start", "js_heat", "js_cool", "field_disagreement", "twin_minus_field_C"])
        writer.writerows(results)
    n = len(results)
    print(f"Field call disagreement: {sum(r[3] for r in results)}/{n}")
    print(f"Room bias: {sum(r[4] for r in results)/n:+.3f} C")
    print(f"Room RMSE: {math.sqrt(sum(r[4]**2 for r in results)/n):.3f} C")
    print(out)


if __name__ == "__main__":
    main()
