"""Generate normal_hook.js from Lesson 3 graph JSONL (same source as the .bog)."""
from __future__ import annotations

import argparse
from pathlib import Path

from generate_bog import DEFAULT_GRAPH, load_graph
from deploy_paths import GRAPH_REL, repo_relative
from reference import default_setpoint_C

ROOT = Path(__file__).resolve().parent


HOOK_TEMPLATE = '''/**
 * Normal Framework hook generated from Lesson 3 graph JSONL.
 * Graph: {graph}
 *
 * Same heating hysteresis as Lesson 2 CDL. No heat-balance math.
 *
 *   const {{ stepHeating, resetHeating }} = require("./normal_hook.js");
 *   resetHeating(false);
 *   const heating = stepHeating(tSetC, tRoomC);
 */

const DEFAULT_TSET_C = {tset};
const DEFAULT_BAND_K = {band};

let heating = false;

function resetHeating(initial = false) {{
  heating = Boolean(initial);
}}

function stepHeating(tSetC, tRoomC, bandK = DEFAULT_BAND_K) {{
  const errorK = Number(tSetC) - Number(tRoomC);
  if (!heating && errorK > bandK) {{
    heating = true;
  }} else if (heating && errorK < -bandK) {{
    heating = false;
  }}
  return heating;
}}

function runStaircase(tSetC = DEFAULT_TSET_C) {{
  resetHeating(false);
  const offsets = [0, -1, 0, 1, 0, -0.5, -1, 0.5, 1];
  return offsets.map((offset) => {{
    const tRoomC = tSetC + offset;
    return {{ tRoomC, heating: stepHeating(tSetC, tRoomC) }};
  }});
}}

module.exports = {{
  DEFAULT_TSET_C,
  DEFAULT_BAND_K,
  resetHeating,
  stepHeating,
  runStaircase,
}};

if (require.main === module) {{
  const expected = [false, true, true, false, false, false, true, true, false];
  const rows = runStaircase(DEFAULT_TSET_C);
  let ok = true;
  rows.forEach((row, i) => {{
    const pass = row.heating === expected[i];
    if (!pass) ok = false;
    console.log(
      `${{pass ? "PASS" : "FAIL"}} TRoom=${{row.tRoomC.toFixed(1)}} heating=${{row.heating}}`,
    );
  }});
  if (!ok) process.exit(1);
  console.log("PASS: normal_hook.js staircase matches Lesson 2 reference");
}}
'''


def band_from_graph(nodes: list[dict]) -> float:
    for node in nodes:
        if node.get("cdl") == "CDL.Reals.Hysteresis" and "uHigh" in node:
            return float(node["uHigh"])
    return 0.5


def write_hook(graph_path: Path, out_path: Path) -> Path:
    nodes, _edges = load_graph(graph_path)
    text = HOOK_TEMPLATE.format(
        graph=repo_relative(graph_path, fallback=GRAPH_REL),
        tset=f"{default_setpoint_C():.1f}",
        band=band_from_graph(nodes),
    )
    out_path.write_text(text, encoding="utf-8", newline="\n")
    return out_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--graph", type=Path, default=DEFAULT_GRAPH)
    parser.add_argument("--out", type=Path, default=ROOT / "normal_hook.js")
    args = parser.parse_args(argv)
    if not args.graph.is_file():
        raise SystemExit(f"FAIL: missing {args.graph}. Run labs/tutorial03/run_all.py first.")
    path = write_hook(args.graph, args.out)
    print(f"PASS: wrote {path} from {repo_relative(args.graph)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
