'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { answers, expected } = require('./controller_vectors');
const CONTROLLER = path.resolve(__dirname, '../../energyplus-twin/controller');
const core = require(path.join(CONTROLLER, 'thermostat_core.js'));

test('thermostat_core.js gives the golden answers and has the shared constants', () => {
  assert.deepEqual(answers(core), expected);
  assert.deepEqual([core.BAND_K, core.MARGIN_K, core.LIMITS_C, core.MINUTES_TO_PROVE, core.POWER_ON_W, core.POWER_OFF_W],
    [0.5, 2, { low: 12, high: 32, gap: 1 }, 2, 100, 20]);
});

test('thermostat_core.js also loads as a browser script', () => {
  const context = {};
  vm.createContext(context);
  for (const name of ['heating_thermostat.cdl.js', 'thermostat_core.js']) vm.runInContext(fs.readFileSync(path.join(CONTROLLER, name), 'utf8'), context);
  assert.deepEqual({ ...context.ThermostatCore.thermostat({ heating: false, cooling: false }, 21, 24, 18) }, { heating: true, cooling: false });
});

test('the translated CDL does what HeatingThermostat.mo says, step by step, over a long random walk', () => {
  const said = (memory, heat, cool, zone) => { // the equations of the .mo file, written down once more
    const block = (u, was) => (!was && u > 0.5) || (was && u >= -0.5);
    return { heating: block(heat - zone, memory.heating), cooling: block(zone - cool, memory.cooling) };
  };
  let seed = 7;
  const random = () => (seed = (seed * 48271) % 2147483647) / 2147483647;
  let zone = 20, mine = { heating: false, cooling: false }, theirs = mine, changes = 0;
  for (let i = 0; i < 20000; i++) {
    const heat = 20 + Math.round(random() * 4) / 2, cool = heat + 1 + Math.round(random() * 4) / 2;
    zone = Math.min(29, Math.max(15, Math.round((zone + (random() - 0.5) * 0.9) * 10) / 10)); // tenths, so that the limits themselves are met
    const before = theirs;
    mine = core.thermostat(mine, heat, cool, zone);
    theirs = said(theirs, heat, cool, zone);
    assert.deepEqual(mine, theirs, `step ${i}: ${zone} between ${heat} and ${cool}`);
    changes += before.heating !== theirs.heating || before.cooling !== theirs.cooling;
  }
  assert.ok(changes > 500, String(changes));
  for (const nothing of [NaN, null, undefined, Infinity]) assert.deepEqual(core.thermostat({ heating: true, cooling: false }, 21, 24, nothing), { heating: true, cooling: false });
});
