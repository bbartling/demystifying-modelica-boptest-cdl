// MADE BY controller/translate_cdl.py. DO NOT EDIT. The source is HeatingThermostat.mo of Lesson 2; change that and translate again.
// source sha256: de05427d6b86421f67a9c4d92b9ef37c8fe508f954beb986f9cd94dc1d1b2a0d
// modelica-json 9f6ec3daa095, Buildings 13.0.1, obc 28d8338d7818
// The code of the blocks and of the sequence below was made by obc, https://github.com/normalframework/obc :
// Copyright (c) 2024-2026 Normal Software, Inc.
// Permission to use, copy, modify, and/or distribute this software for any purpose with or without fee is hereby granted, provided that the
// above copyright notice and this permission notice appear in all copies. THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS ALL
// WARRANTIES WITH REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS. IN NO EVENT SHALL THE AUTHOR BE
// LIABLE FOR ANY SPECIAL, DIRECT, INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS,
// WHETHER IN AN ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION, ARISING OUT OF OR IN CONNECTION WITH THE USE OR PERFORMANCE OF THIS
// SOFTWARE.
'use strict';

(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.HeatingThermostatCdl = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  const files = {
    'Buildings/Controls/OBC/CDL/Reals/Hysteresis': function (module, require) {
/**
 * Hysteresis block that transforms a Real input to a Boolean signal with hysteresis.
 * Switches y true when u > uHigh, and switches y false when u < uLow.
 * 
 * @param {Object} params - The parameters object.
 * @param {number} params.uLow - If y=true and u < uLow, switch to y=false.
 * @param {number} params.uHigh - If y=false and u > uHigh, switch to y=true.
 * @param {boolean} [params.pre_y_start=false] - Initial output value.
 * 
 * @returns {Object} - The output object.
 * @returns {boolean} output.y - Boolean output signal.
 */
function hysteresis({ uLow, uHigh, pre_y_start = false } = {}) {
  if (uHigh <= uLow) {
    throw new Error("Hysteresis limits wrong: uHigh must be larger than uLow");
  }
  let prevY = pre_y_start;
  return ({ u = 0 } = {}) => {
    u = u ?? 0;
    uHigh = uHigh ?? 0;
    uLow = uLow ?? 0;
    pre_y_start = pre_y_start ?? false;
    const y = (!prevY && u > uHigh) || (prevY && u >= uLow);
    prevY = y;
    return { y };
  };
}

module.exports = hysteresis;
    },
    'Buildings/Controls/OBC/CDL/Reals/Subtract': function (module, require) {
/**
 * Subtract block that outputs the difference of the two inputs
 * 
 * @param {Object} input - The input object.
 * @param {number} input.u1 - Connector of Real input signal 1.
 * @param {number} input.u2 - Connector of Real input signal 2.
 * 
 * @returns {Object} - The output object.
 * @returns {number} output.y - Connector of Real output signal.
 */

function subtract({ } = {}) {
  return ({ u1 = 0, u2 = 0 }) => {
    return { y: (u1 ?? 0) - (u2 ?? 0) };
  }
}


module.exports = subtract;
    },
    'sequence': function (module, require) {
// http://example.org#HeatingThermostat
const hysteresis_c86ef565 = require("./Buildings/Controls/OBC/CDL/Reals/Hysteresis");
const subtract_040901c2 = require("./Buildings/Controls/OBC/CDL/Reals/Subtract");

module.exports = (
  
) => {
  // http://example.org#HeatingThermostat.errCoo
  const errCooFn = subtract_040901c2({});
  // http://example.org#HeatingThermostat.hysCoo
  const hysCooFn = hysteresis_c86ef565({ pre_y_start: false, uHigh: 0.5, uLow: -0.5 });
  // http://example.org#HeatingThermostat.errHea
  const errHeaFn = subtract_040901c2({});
  // http://example.org#HeatingThermostat.hysHea
  const hysHeaFn = hysteresis_c86ef565({ pre_y_start: false, uHigh: 0.5, uLow: -0.5 });

  return (
    { TRoom, TSetCool, TSetHeat }
  ) => {
    const errCoo = errCooFn({ u1: TRoom, u2: TSetCool });
    const hysCoo = hysCooFn({ u: errCoo.y });
    const errHea = errHeaFn({ u1: TSetHeat, u2: TRoom });
    const hysHea = hysHeaFn({ u: errHea.y });

    return { cooling: hysCoo.y, heating: hysHea.y };
  }
}
    },
  };
  const ORDER = ['hysCoo', 'hysHea']; // the blocks with a memory, as the sequence makes them
  const REMEMBERS = { 'Buildings/Controls/OBC/CDL/Reals/Hysteresis': 'pre_y_start' };

  /** One step: what the blocks remembered before (true or false by name, or nothing at the very first) and the inputs in, outputs and memory out. */
  function run(memory, inputs) {
    const next = {};
    let at = 0;
    const load = (name) => {
      const module = { exports: {} };
      files[name](module, (path) => load(path.slice(2)));
      const make = module.exports;
      if (!REMEMBERS[name]) return make;
      return (given) => {
        const mine = ORDER[at++];
        const step = make(typeof memory[mine] === 'boolean' ? { ...given, [REMEMBERS[name]]: memory[mine] } : given);
        return (u) => { const out = step(u); next[mine] = out.y; return out; };
      };
    };
    return { outputs: load('sequence')()(inputs), memory: next };
  }

  return { run, blocks: ORDER };
});
