"""Generate normal_hook.js from Lesson 4 graph JSONL (same source as the .bog).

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
 * Normal Framework hook generated from Lesson 4 graph JSONL.
 * Graph: {graph}
 * Route: generated from the CDL graph. tests/test_thermostat_parity.py compares it with a recorded FMU run.
 *
 * Same heat+cool hysteresis as Lesson 2 CDL. No heat-balance math.
 * {setpoint_note} ({tset_heat}/{tset_cool} C).
 *
 *   const {{ stepHvac, resetHvac }} = require("./normal_hook.js");
 *   resetHvac();
 *   const {{ heating, cooling }} = stepHvac(tSetHeatC, tSetCoolC, tRoomC);
 */

const DEFAULT_TSET_HEAT_C = {tset_heat};
const DEFAULT_TSET_COOL_C = {tset_cool};
const DEFAULT_TSET_C = DEFAULT_TSET_HEAT_C;
const DEFAULT_BAND_K = {band};

/** One controller with its own memory. Use one per zone; the functions below share a single zone. */
function createThermostat(initialHeat = false, initialCool = false) {{
  let heat = Boolean(initialHeat);
  let cool = Boolean(initialCool);
  return {{
    step(tSetHeatC, tSetCoolC, tRoomC, bandK = DEFAULT_BAND_K) {{
      const heatErrorK = Number(tSetHeatC) - Number(tRoomC);
      const coolErrorK = Number(tRoomC) - Number(tSetCoolC);
      heat = heatErrorK > bandK ? true : heatErrorK < -bandK ? false : heat;
      cool = coolErrorK > bandK ? true : coolErrorK < -bandK ? false : cool;
      return {{ heating: heat, cooling: cool }};
    }},
    reset(heatOn = false, coolOn = false) {{
      heat = Boolean(heatOn);
      cool = Boolean(coolOn);
    }},
  }};
}}

const zone = createThermostat();

function resetHvac(initialHeat = false, initialCool = false) {{
  zone.reset(initialHeat, initialCool);
}}

function resetHeating(initial = false) {{
  resetHvac(initial, false);
}}

function stepHvac(tSetHeatC, tSetCoolC, tRoomC, bandK = DEFAULT_BAND_K) {{
  return zone.step(tSetHeatC, tSetCoolC, tRoomC, bandK);
}}

function stepHeating(tSetC, tRoomC, bandK = DEFAULT_BAND_K) {{
  return stepHvac(tSetC, DEFAULT_TSET_COOL_C, tRoomC, bandK).heating;
}}

/** Zone-temperature deadband bench test: step TRoom through heating hysteresis. */
function runDeadbandBenchTest(tSetC = DEFAULT_TSET_HEAT_C) {{
  resetHvac(false, false);
  const offsets = [0, -1, 0, 1, 0, -0.5, -1, 0.5, 1];
  return offsets.map((offset) => {{
    const tRoomC = tSetC + offset;
    const out = stepHvac(tSetC, DEFAULT_TSET_COOL_C, tRoomC);
    return {{ tRoomC, heating: out.heating, cooling: out.cooling }};
  }});
}}

/** Same bench pattern for cooling deadband (ThermostatTest.mo second half). */
function runCoolDeadbandBenchTest(tSetCoolC = DEFAULT_TSET_COOL_C) {{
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
  createThermostat,
  resetHvac,
  resetHeating,
  stepHvac,
  stepHeating,
  runDeadbandBenchTest,
  runCoolDeadbandBenchTest,
}};

if (require.main === module) {{
  const expected = [false, true, true, false, false, false, true, true, false];
  const rows = runDeadbandBenchTest(DEFAULT_TSET_HEAT_C);
  let ok = true;
  rows.forEach((row, i) => {{
    const pass = row.heating === expected[i] && row.cooling === false;
    if (!pass) ok = false;
    console.log(
      `${{pass ? "PASS" : "FAIL"}} heat TRoom=${{row.tRoomC.toFixed(1)}} heating=${{row.heating}} cooling=${{row.cooling}}`,
    );
  }});
  const coolRows = runCoolDeadbandBenchTest(DEFAULT_TSET_COOL_C);
  coolRows.forEach((row, i) => {{
    const pass = row.cooling === expected[i] && row.heating === false;
    if (!pass) ok = false;
    console.log(
      `${{pass ? "PASS" : "FAIL"}} cool TRoom=${{row.tRoomC.toFixed(1)}} heating=${{row.heating}} cooling=${{row.cooling}}`,
    );
  }});
  if (!ok) process.exit(1);
  console.log("PASS: normal_hook.js deadband bench tests match Lesson 2 reference");
}}
'''


def band_from_graph(nodes: list[dict]) -> float:
    hysteresis = [
        node for node in nodes if node.get("cdl") == "CDL.Reals.Hysteresis"
    ]
    required = {"uHigh", "uLow", "pre_y_start"}
    if len(hysteresis) != 2 or any(not required.issubset(node) for node in hysteresis):
        raise ValueError("NF hook requires two fully specified Hysteresis nodes")
    params = {(float(n["uHigh"]), float(n["uLow"]), n["pre_y_start"]) for n in hysteresis}
    if len(params) != 1:
        raise ValueError("NF hook requires matching Hysteresis parameters on every node")
    high, low, initial = next(iter(params))
    if not 0 < high < float("inf") or low != -high or initial is not False:
        raise ValueError(
            "NF hook currently supports symmetric hysteresis thresholds and "
            "pre_y_start=false only"
        )
    return high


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
    nodes, edges = load_graph(graph_path)
    # This template implements exactly these two signed error paths.
    expected = [
        ("TSetHeat", "errHea.u1"), ("TRoom", "errHea.u2"),
        ("errHea.y", "hysHea.u"), ("hysHea.y", "heating"),
        ("TRoom", "errCoo.u1"), ("TSetCool", "errCoo.u2"),
        ("errCoo.y", "hysCoo.u"), ("hysCoo.y", "cooling"),
    ]
    blocks = {"errHea": "CDL.Reals.Subtract", "errCoo": "CDL.Reals.Subtract",
              "hysHea": "CDL.Reals.Hysteresis", "hysCoo": "CDL.Reals.Hysteresis",
              "TSetHeat": "RealInput", "TSetCool": "RealInput", "TRoom": "RealInput",
              "heating": "BooleanOutput", "cooling": "BooleanOutput"}
    if (len(nodes) != len(blocks) or {n["id"]: n["cdl"] for n in nodes} != blocks
            or sorted((e["from"], e["to"]) for e in edges) != sorted(expected)):
        raise ValueError("NF template cannot represent this wiring or block layout")
    heat, cool = documented_setpoints() if documented_defaults else live_setpoints()
    text = HOOK_TEMPLATE.format(
        graph=repo_relative(graph_path, fallback=GRAPH_REL),
        tset_heat=repr(float(heat)),
        tset_cool=repr(float(cool)),
        band=band_from_graph(nodes),
        setpoint_note=(
            "Documented defaults are labs/house.json"
            if documented_defaults
            else "Embedded fallback setpoints from Lesson 0 tuning or house.json defaults"
        ),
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
        raise SystemExit(f"FAIL: missing {args.graph}. Run labs/tutorial04/run_all.py first.")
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
