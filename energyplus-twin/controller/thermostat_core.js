// The one copy of the Lesson 2 CDL thermostat (HeatingThermostat.mo) for the EnergyPlus twin.
//
// Used by the Normal Framework hook (edge_twin.js in nf-hvac-functional-test, which deploy_nf.py bundles this into),
// by the Python controller service (controller_service.py, which mirrors these functions and is held to vectors.json)
// and by the tests. Plain functions and constants: no Normal Framework, BACnet, HTTP or Node imports.
// CommonJS in Node, the global ThermostatCore in a browser.
'use strict';

(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.ThermostatCore = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  const BAND_K = 0.5; // HeatingThermostat.mo: on above +0.5 K, off below -0.5 K, otherwise keep the last call
  const MARGIN_K = 2.0; // a call opens the setpoint by this much: full capacity, yet the house stays safe if the controller goes away
  const LIMITS_C = { low: 12, high: 32, gap: 1 }; // allowed setpoints, heating at least 1 K below cooling
  const SETPOINT_C = 200 / 9; // 72 °F
  const DEADBAND_C = 10 / 9; // 2 °F between heating and cooling
  const MINUTES_TO_PROVE = 2; // a call must have held this long before the unit is judged
  const POWER_ON_W = 100; // above this the unit is running
  const POWER_OFF_W = 20; // below this the unit is off

  /** One hysteresis block for heating and one for cooling. */
  function thermostat(memory, heatSpC, coolSpC, zoneC, bandK = BAND_K) {
    const uHeat = heatSpC - zoneC;
    const uCool = zoneC - coolSpC;
    return {
      heating: uHeat > bandK ? true : uHeat < -bandK ? false : memory.heating,
      cooling: uCool > bandK ? true : uCool < -bandK ? false : memory.cooling,
    };
  }

  /** The one setpoint that a person sees -> where heating and cooling begin. */
  const effective = (setpointC) => ({ heat_c: setpointC - DEADBAND_C / 2, cool_c: setpointC + DEADBAND_C / 2 });

  /** Thermostat call -> writable points of the twin server. */
  function commands(callNow, heatSpC, coolSpC, fan) {
    return {
      heating_setpoint_c: heatSpC + (callNow.heating ? MARGIN_K : -MARGIN_K),
      cooling_setpoint_c: coolSpC + (callNow.cooling ? -MARGIN_K : MARGIN_K),
      unit_enable: callNow.heating || callNow.cooling ? 1 : 0,
      fan_override: fan === 'on' ? 1 : null,
    };
  }

  /** Functional check, from Lesson 8: did the unit do what the thermostat asked for? null while it is too early to tell. */
  function proveResponse(applied, heldMinutes, points) {
    if (heldMinutes < MINUTES_TO_PROVE) return null;
    const heat = points.heating_power_w;
    const cool = points.cooling_power_w;
    if (applied.heating) return { ok: heat > POWER_ON_W, text: 'heating call, unit at ' + Math.round(heat) + ' W' };
    if (applied.cooling) return { ok: cool > POWER_ON_W, text: 'cooling call, unit at ' + Math.round(cool) + ' W' };
    return { ok: heat + cool < POWER_OFF_W, text: 'no call, unit at ' + Math.round(heat + cool) + ' W' };
  }

  return { BAND_K, MARGIN_K, LIMITS_C, SETPOINT_C, DEADBAND_C, effective, MINUTES_TO_PROVE, POWER_ON_W, POWER_OFF_W, thermostat, commands, proveResponse };
});
