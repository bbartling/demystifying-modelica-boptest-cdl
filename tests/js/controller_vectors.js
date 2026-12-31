'use strict';
const fs = require('node:fs');
const path = require('node:path');
const CONTROLLER = path.resolve(__dirname, '../../energyplus-twin/controller');
const vectors = JSON.parse(fs.readFileSync(path.join(CONTROLLER, 'vectors.json'), 'utf8'));
const { heat: HEAT, cool: COOL } = vectors.setpoints_c;

function answers(impl) {
  return {
    thermostat: vectors.thermostat.map((v) => impl.thermostat(v.memory, HEAT, COOL, v.zone_temp_c)),
    commands: vectors.commands.map((v) => impl.commands(v.call, HEAT, COOL, v.fan)),
    prove: vectors.prove.map((v) => impl.proveResponse(v.applied, v.held_minutes, v.points)),
  };
}
const expected = Object.fromEntries(['thermostat', 'commands', 'prove'].map((k) => [k, vectors[k].map((v) => v.expect)]));

module.exports = { answers, expected };
