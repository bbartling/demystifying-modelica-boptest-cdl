/**
 * Lesson 15 IoT edge CDL hook (Normal Framework / embedded controller).
 * Same hysteresis graph as HeatingThermostat.mo (Buildings.Controls.OBC.CDL.Reals.Hysteresis).
 *
 *   const { stepHvac, resetHvac } = require("./edge_cdl.js");
 *   resetHvac();
 *   const { heating, cooling } = stepHvac(tSetHeatC, tSetCoolC, tRoomC);
 */

const DEFAULT_BAND_K = 0.5;

function createThermostat(initialHeat = false, initialCool = false) {
  let heat = Boolean(initialHeat);
  let cool = Boolean(initialCool);
  return {
    step(tSetHeatC, tSetCoolC, tRoomC, bandK = DEFAULT_BAND_K) {
      const heatErrorK = Number(tSetHeatC) - Number(tRoomC);
      const coolErrorK = Number(tRoomC) - Number(tSetCoolC);
      heat = heatErrorK > bandK ? true : heatErrorK < -bandK ? false : heat;
      cool = coolErrorK > bandK ? true : coolErrorK < -bandK ? false : cool;
      if (heat && cool) {
        throw new Error("CDL heating and cooling both true");
      }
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

function stepHvac(tSetHeatC, tSetCoolC, tRoomC, bandK = DEFAULT_BAND_K) {
  return zone.step(tSetHeatC, tSetCoolC, tRoomC, bandK);
}

module.exports = {
  DEFAULT_BAND_K,
  createThermostat,
  resetHvac,
  stepHvac,
};