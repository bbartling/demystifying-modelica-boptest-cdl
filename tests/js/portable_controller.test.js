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
  vm.runInContext(fs.readFileSync(path.join(CONTROLLER, 'thermostat_core.js'), 'utf8'), context);
  assert.equal(typeof context.ThermostatCore.thermostat, 'function');
});
