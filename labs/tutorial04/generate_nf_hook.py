"""Generate normal_hook.js from Lesson 3 graph JSONL (same source as the .bog).

Tracked labs/tutorial04/normal_hook.js uses documented labs/house.json defaults
(21/24 C) so Lesson 0 G36 results cannot dirty git. Per-run hooks that may pick
up G36 setpoints are written under labs/tutorial04/results/ (gitignored).
"""
from __future__ import annotations

import argparse
from pathlib import Path

from generate_bog import DEFAULT_GRAPH, load_graph
from deploy_paths import GRAPH_REL, repo_relative
from reference import documented_setpoints, live_setpoints

ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "results"


HOOK_TEMPLATE = '''/**
 * Normal Framework hook generated from Lesson 3 graph JSONL.
 * Graph: {graph}
 *
 * Same heat+cool hysteresis as Lesson 2 CDL. No heat-balance math.
 * Documented defaults are labs/house.json ({tset_heat}/{tset_cool} C).
 *
 *   const {{ stepHvac, resetHvac }} = require("./normal_hook.js");
 *   resetHvac();
 *   const {{ heating, cooling }} = stepHvac(tSetHeatC, tSetCoolC, tRoomC);
 */

const DEFAULT_TSET_HEAT_C = {tset_heat};
const DEFAULT_TSET_COOL_C = {tset_cool};
const DEFAULT_TSET_C = DEFAULT_TSET_HEAT_C;
const DEFAULT_BAND_K = {band};

let heating = false;
let cooling = false;

function resetHvac(initialHeat = false, initialCool = false) {{
  heating = Boolean(initialHeat);
  cooling = Boolean(initialCool);
}}

function resetHeating(initial = false) {{
  resetHvac(initial, false);
}}

function stepHvac(tSetHeatC, tSetCoolC, tRoomC, bandK = DEFAULT_BAND_K) {{
  const heatErrorK = Number(tSetHeatC) - Number(tRoomC);
  if (!heating && heatErrorK > bandK) {{
    heating = true;
  }} else if (heating && heatErrorK < -bandK) {{
    heating = false;
  }}

  const coolErrorK = Number(tRoomC) - Number(tSetCoolC);
  if (!cooling && coolErrorK > bandK) {{
    cooling = true;
  }} else if (cooling && coolErrorK < -bandK) {{
    cooling = false;
  }}
  return {{ heating, cooling }};
}}

function stepHeating(tSetC, tRoomC, bandK = DEFAULT_BAND_K) {{
  return stepHvac(tSetC, DEFAULT_TSET_COOL_C, tRoomC, bandK).heating;
}}

function runStaircase(tSetC = DEFAULT_TSET_HEAT_C) {{
  resetHvac(false, false);
  const offsets = [0, -1, 0, 1, 0, -0.5, -1, 0.5, 1];
  return offsets.map((offset) => {{
    const tRoomC = tSetC + offset;
    const out = stepHvac(tSetC, DEFAULT_TSET_COOL_C, tRoomC);
    return {{ tRoomC, heating: out.heating, cooling: out.cooling }};
  }});
}}

function runCoolStaircase(tSetCoolC = DEFAULT_TSET_COOL_C) {{
  resetHvac(false, false);
  const offsets = [0, 1, 0, -1, 0, 0.5, 1, -0.5, -1];
  return offsets.map((offset) => {{
    const tRoomC = tSetCoolC + offset;
    const out = stepHvac(DEFAULT_TSET_HEAT_C, tSetCoolC, tRoomC);
    return {{ tRoomC, heating: out.heating, cooling: out.cooling }};
  }});
}}

module.exports = {{
  DEFAULT_TSET_C,
  DEFAULT_TSET_HEAT_C,
  DEFAULT_TSET_COOL_C,
  DEFAULT_BAND_K,
  resetHvac,
  resetHeating,
  stepHvac,
  stepHeating,
  runStaircase,
  runCoolStaircase,
}};

if (require.main === module) {{
  const expected = [false, true, true, false, false, false, true, true, false];
  const rows = runStaircase(DEFAULT_TSET_HEAT_C);
  let ok = true;
  rows.forEach((row, i) => {{
    const pass = row.heating === expected[i] && row.cooling === false;
    if (!pass) ok = false;
    console.log(
      `${{pass ? "PASS" : "FAIL"}} heat TRoom=${{row.tRoomC.toFixed(1)}} heating=${{row.heating}} cooling=${{row.cooling}}`,
    );
  }});
  const coolRows = runCoolStaircase(DEFAULT_TSET_COOL_C);
  coolRows.forEach((row, i) => {{
    const pass = row.cooling === expected[i] && row.heating === false;
    if (!pass) ok = false;
    console.log(
      `${{pass ? "PASS" : "FAIL"}} cool TRoom=${{row.tRoomC.toFixed(1)}} heating=${{row.heating}} cooling=${{row.cooling}}`,
    );
  }});
  if (!ok) process.exit(1);
  console.log("PASS: normal_hook.js heat and cool staircases match Lesson 2 reference");
}}
'''


def band_from_graph(nodes: list[dict]) -> float:
    for node in nodes:
        if node.get("cdl") == "CDL.Reals.Hysteresis" and "uHigh" in node:
            return float(node["uHigh"])
    return 0.5


def write_hook(
    graph_path: Path,
    out_path: Path,
    *,
    documented_defaults: bool = True,
) -> Path:
    """Write a Normal Framework hook.

    documented_defaults=True (default) uses labs/house.json only so the tracked
    file stays byte-stable. Pass False to embed live Lesson 0 G36 setpoints in a
    gitignored results/ copy.
    """
    nodes, _edges = load_graph(graph_path)
    heat, cool = documented_setpoints() if documented_defaults else live_setpoints()
    text = HOOK_TEMPLATE.format(
        graph=repo_relative(graph_path, fallback=GRAPH_REL),
        tset_heat=f"{heat:.1f}",
        tset_cool=f"{cool:.1f}",
        band=band_from_graph(nodes),
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(text, encoding="utf-8", newline="\n")
    return out_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--graph", type=Path, default=DEFAULT_GRAPH)
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Output path (default: results/normal_hook.js with live setpoints)",
    )
    parser.add_argument(
        "--tracked",
        action="store_true",
        help="Rewrite the tracked normal_hook.js with labs/house.json defaults only",
    )
    args = parser.parse_args(argv)
    if not args.graph.is_file():
        raise SystemExit(f"FAIL: missing {args.graph}. Run labs/tutorial03/run_all.py first.")
    if args.tracked:
        out = args.out or (ROOT / "normal_hook.js")
        path = write_hook(args.graph, out, documented_defaults=True)
    else:
        out = args.out or (RESULTS / "normal_hook.js")
        path = write_hook(args.graph, out, documented_defaults=False)
    print(f"PASS: wrote {path} from {repo_relative(args.graph)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
