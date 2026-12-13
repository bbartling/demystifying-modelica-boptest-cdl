/**
 * Normal Framework hook generated from Lesson 3 graph JSONL.
 * Graph: /agent/repos/demystifying-modelica-boptest-cdl/labs/tutorial03/results/HeatingThermostat.graph.jsonl
 *
 * Same heating hysteresis as Lesson 2 CDL. No heat-balance math.
 *
 *   const { stepHeating, resetHeating } = require("./normal_hook.js");
 *   resetHeating(false);
 *   const heating = stepHeating(tSetC, tRoomC);
 */

const DEFAULT_TSET_C = 21.0;
const DEFAULT_BAND_K = 0.5;

let heating = false;

function resetHeating(initial = false) {
  heating = Boolean(initial);
}

function stepHeating(tSetC, tRoomC, bandK = DEFAULT_BAND_K) {
  const errorK = Number(tSetC) - Number(tRoomC);
  if (!heating && errorK > bandK) {
    heating = true;
  } else if (heating && errorK < -bandK) {
    heating = false;
  }
  return heating;
}

function runStaircase(tSetC = DEFAULT_TSET_C) {
  resetHeating(false);
  const offsets = [0, -1, 0, 1, 0, -0.5, -1, 0.5, 1];
  return offsets.map((offset) => {
    const tRoomC = tSetC + offset;
    return { tRoomC, heating: stepHeating(tSetC, tRoomC) };
  });
}

module.exports = {
  DEFAULT_TSET_C,
  DEFAULT_BAND_K,
  resetHeating,
  stepHeating,
  runStaircase,
};

if (require.main === module) {
  const expected = [false, true, true, false, false, false, true, true, false];
  const rows = runStaircase(DEFAULT_TSET_C);
  let ok = true;
  rows.forEach((row, i) => {
    const pass = row.heating === expected[i];
    if (!pass) ok = false;
    console.log(
      `${pass ? "PASS" : "FAIL"} TRoom=${row.tRoomC.toFixed(1)} heating=${row.heating}`,
    );
  });
  if (!ok) process.exit(1);
  console.log("PASS: normal_hook.js staircase matches Lesson 2 reference");
}
