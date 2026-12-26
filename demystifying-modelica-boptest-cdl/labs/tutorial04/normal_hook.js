/**
 * Normal Framework hook generated from Lesson 4 graph JSONL.
 * Graph: labs/tutorial04/results/HeatingThermostat.graph.jsonl
 * Route: generated from the CDL graph. tests/test_thermostat_parity.py compares it with a recorded FMU run.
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

/** One controller with its own memory. Use one per zone; the functions below share a single zone. */
function createThermostat(initialHeat = false, initialCool = false) {
  let heat = Boolean(initialHeat);
  let cool = Boolean(initialCool);
  return {
    step(tSetHeatC, tSetCoolC, tRoomC, bandK = DEFAULT_BAND_K) {
      const heatErrorK = Number(tSetHeatC) - Number(tRoomC);
      const coolErrorK = Number(tRoomC) - Number(tSetCoolC);
      heat = heatErrorK > bandK ? true : heatErrorK < -bandK ? false : heat;
      cool = coolErrorK > bandK ? true : coolErrorK < -bandK ? false : cool;
      return { heating: heat, cooling: cool };
    },
    reset(heatOn = false, coolOn = false) {
      heat = Boolean(heatOn);
      cool = Boolean(coolOn);
    },
  };
}

const zone = createThermostat();

function resetHvac(initialHeat = false, initialCool = false) {
  zone.reset(initialHeat, initialCool);
}

function resetHeating(initial = false) {
  resetHvac(initial, false);
}

function stepHvac(tSetHeatC, tSetCoolC, tRoomC, bandK = DEFAULT_BAND_K) {
  return zone.step(tSetHeatC, tSetCoolC, tRoomC, bandK);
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
  createThermostat,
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
