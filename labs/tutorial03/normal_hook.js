/**
 * Normal Framework hook: same heating hysteresis as Lesson 2 CDL / Python.
 *
 * error = tSetC - tRoomC
 * ON when error > bandK, OFF when error < -bandK, else hold.
 *
 * Load this file in a Normal Framework point/program hook that can call
 * stepHeating(tSetC, tRoomC) each scan. Defaults match labs/house.json (21 C).
 *
 * This is application logic only — no heat-balance math.
 */

const DEFAULT_TSET_C = 21.0;
const DEFAULT_BAND_K = 0.5;

let heating = false;

function resetHeating(initial = false) {
  heating = Boolean(initial);
}

/**
 * @param {number} tSetC heating setpoint, C
 * @param {number} tRoomC measured room air temperature, C
 * @param {number} [bandK=0.5] half-band in kelvin / degC
 * @returns {boolean} heating command
 */
function stepHeating(tSetC, tRoomC, bandK = DEFAULT_BAND_K) {
  const errorK = Number(tSetC) - Number(tRoomC);
  if (!heating && errorK > bandK) {
    heating = true;
  } else if (heating && errorK < -bandK) {
    heating = false;
  }
  return heating;
}

/**
 * Run the Lesson 2 open-loop staircase for a given setpoint.
 * @param {number} [tSetC=21]
 * @returns {{tRoomC:number, heating:boolean}[]}
 */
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

// Allow `node normal_hook.js` smoke check without a test harness.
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
