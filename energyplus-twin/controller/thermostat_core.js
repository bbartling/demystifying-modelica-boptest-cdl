// The one thermostat of the EnergyPlus twin. Its logic is heating_thermostat.cdl.js, which translate_cdl.py makes from the CDL of Lesson 2
// (HeatingThermostat.mo) with the translator of Normal Framework. Here is only what stands around it: setpoints, limits and the twin's points.
//
// Used by the Normal Framework hook (edge_twin.js in nf-hvac-functional-test, which deploy_nf.py bundles this into),
// by the Python controller service (controller_service.py, which mirrors these functions and is held to vectors.json)
// and by the tests. Plain functions and constants: no Normal Framework, BACnet, HTTP or Node imports.
// CommonJS in Node, the global ThermostatCore in a browser, which loads heating_thermostat.cdl.js first.
'use strict';

(function (root, factory) {
  const api = factory(typeof module === 'object' && module.exports ? require('./heating_thermostat.cdl.js') : root.HeatingThermostatCdl);
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.ThermostatCore = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function (cdl) {
  const BAND_K = 0.5; // uHigh and -uLow of HeatingThermostat.mo, for pages and texts: on above +0.5 K, off below -0.5 K, otherwise keep the last call
  const MARGIN_K = 2.0; // a call opens the setpoint by this much: full capacity, yet the house stays safe if the controller goes away
  const LIMITS_C = { low: 12, high: 32, gap: 1 }; // allowed setpoints, heating at least 1 K below cooling
  const SETPOINT_C = 200 / 9; // 72 °F
  const DEADBAND_C = 10 / 9; // 2 °F between heating and cooling
  const MINUTES_TO_PROVE = 2; // a call must have held this long before the unit is judged
  const POWER_ON_W = 100; // above this the unit is running
  const POWER_OFF_W = 20; // below this the unit is off

  /** One step of the CDL sequence. What its two hysteresis blocks remember comes in and goes out, so the caller can store it. Only differences count, so °C does as well as K. */
  function thermostat(memory, heatSpC, coolSpC, zoneC) {
    if (![heatSpC, coolSpC, zoneC].every(Number.isFinite)) return { heating: memory.heating, cooling: memory.cooling }; // no reading changes no call
    const { heating, cooling } = cdl.run({ hysHea: memory.heating, hysCoo: memory.cooling }, { TSetHeat: heatSpC, TSetCool: coolSpC, TRoom: zoneC }).outputs;
    return { heating, cooling };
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
