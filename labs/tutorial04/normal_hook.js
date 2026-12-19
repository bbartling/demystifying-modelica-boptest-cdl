/**
 * Normal Framework hook generated from Lesson 4 graph JSONL.
 * Graph: labs/tutorial04/results/HeatingThermostat.graph.jsonl
 *
 * Same heat+cool hysteresis as Lesson 2 CDL. No heat-balance math.
 * Documented defaults are labs/house.json (21.0/24.0 C).
 *
 *   const { stepHvac, resetHvac } = require("./normal_hook.js");
 *   resetHvac();
 *   const { heating, cooling } = stepHvac(tSetHeatC, tSetCoolC, tRoomC);
 */

const DEFAULT_TSET_HEAT_C = 21.0;
const DEFAULT_TSET_COOL_C = 24.0;
const DEFAULT_TSET_C = DEFAULT_TSET_HEAT_C;
const DEFAULT_BAND_K = 0.5;

let heating = false;
let cooling = false;

function resetHvac(initialHeat = false, initialCool = false) {
  heating = Boolean(initialHeat);
  cooling = Boolean(initialCool);
}

function resetHeating(initial = false) {
  resetHvac(initial, false);
}

function stepHvac(tSetHeatC, tSetCoolC, tRoomC, bandK = DEFAULT_BAND_K) {
  const heatErrorK = Number(tSetHeatC) - Number(tRoomC);
  if (!heating && heatErrorK > bandK) {
    heating = true;
  } else if (heating && heatErrorK < -bandK) {
    heating = false;
  }

  const coolErrorK = Number(tRoomC) - Number(tSetCoolC);
  if (!cooling && coolErrorK > bandK) {
    cooling = true;
  } else if (cooling && coolErrorK < -bandK) {
    cooling = false;
  }
  return { heating, cooling };
}

function stepHeating(tSetC, tRoomC, bandK = DEFAULT_BAND_K) {
  return stepHvac(tSetC, DEFAULT_TSET_COOL_C, tRoomC, bandK).heating;
}

/** Zone-temperature deadband bench test: step TRoom through heating hysteresis. */
function runDeadbandBenchTest(tSetC = DEFAULT_TSET_HEAT_C) {
  resetHvac(false, false);
  const offsets = [0, -1, 0, 1, 0, -0.5, -1, 0.5, 1];
  return offsets.map((offset) => {
    const tRoomC = tSetC + offset;
    const out = stepHvac(tSetC, DEFAULT_TSET_COOL_C, tRoomC);
    return { tRoomC, heating: out.heating, cooling: out.cooling };
  });
}

/** Same bench pattern for cooling deadband (ThermostatTest.mo second half). */
function runCoolDeadbandBenchTest(tSetCoolC = DEFAULT_TSET_COOL_C) {
  resetHvac(false, false);
  const offsets = [0, 1, 0, -1, 0, 0.5, 1, -0.5, -1];
  return offsets.map((offset) => {
    const tRoomC = tSetCoolC + offset;
    const out = stepHvac(DEFAULT_TSET_HEAT_C, tSetCoolC, tRoomC);
    return { tRoomC, heating: out.heating, cooling: out.cooling };
  });
}

module.exports = {
  DEFAULT_TSET_C,
  DEFAULT_TSET_HEAT_C,
  DEFAULT_TSET_COOL_C,
  DEFAULT_BAND_K,
  resetHvac,
  resetHeating,
  stepHvac,
  stepHeating,
  runDeadbandBenchTest,
  runCoolDeadbandBenchTest,
};

if (require.main === module) {
  const expected = [false, true, true, false, false, false, true, true, false];
  const rows = runDeadbandBenchTest(DEFAULT_TSET_HEAT_C);
  let ok = true;
  rows.forEach((row, i) => {
    const pass = row.heating === expected[i] && row.cooling === false;
    if (!pass) ok = false;
    console.log(
      `${pass ? "PASS" : "FAIL"} heat TRoom=${row.tRoomC.toFixed(1)} heating=${row.heating} cooling=${row.cooling}`,
    );
  });
  const coolRows = runCoolDeadbandBenchTest(DEFAULT_TSET_COOL_C);
  coolRows.forEach((row, i) => {
    const pass = row.cooling === expected[i] && row.heating === false;
    if (!pass) ok = false;
    console.log(
      `${pass ? "PASS" : "FAIL"} cool TRoom=${row.tRoomC.toFixed(1)} heating=${row.heating} cooling=${row.cooling}`,
    );
  });
  if (!ok) process.exit(1);
  console.log("PASS: normal_hook.js deadband bench tests match Lesson 2 reference");
}
