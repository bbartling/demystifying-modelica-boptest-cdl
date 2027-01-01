// The one rule for the unit of a temperature: for the page, for the decision of the edge service and for the readings that it sends on.
//
//   temperatureUnit({ device, reviewed, binding }) -> { unit: 'C' | 'F' | '', problem }
//
// A unit can be named in three places: by the device, by the review and by the settings. All that name one have to agree. A unit that nobody
// named, or that is not known here, is a problem and never a guess: 68 °F that is read as °C looks like a reading.
'use strict';

(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.TemperatureUnits = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  const NAMES = {
    F: ['f', 'degf', 'fahr', 'degfahr', 'fahrenheit', 'degfahrenheit', 'degreef', 'degreesf', 'degreefahrenheit', 'degreesfahrenheit'],
    C: ['c', 'degc', 'cel', 'degcel', 'celsius', 'degcelsius', 'degreec', 'degreesc', 'degreecelsius', 'degreescelsius'],
  };
  const SAYS = { device: 'the device', reviewed: 'the review', binding: 'the configuration' };
  /** What a sensor of this kind can measure. Outside of it something is broken, or the unit is another one. */
  const RANGE_C = { zone_temp: [-30, 60], outdoor_temp: [-60, 60] };

  /** Normal Framework writes a unit that a device does not name as UNITS_UNKNOWN or NO_UNITS. */
  const named = (text) => text !== undefined && text !== null && !/^(|units_unknown|no_units)$/i.test(String(text).trim());
  /** 'C', 'F' or '' for a text that names neither: DEG_F, degrees-fahrenheit and °F are the same. */
  function unitOf(text) {
    const plain = String(text === undefined || text === null ? '' : text).toLowerCase().replace(/[\s_.°º-]/g, '');
    return NAMES.F.includes(plain) ? 'F' : NAMES.C.includes(plain) ? 'C' : '';
  }

  function temperatureUnit(given) {
    const rows = Object.keys(SAYS).filter((who) => named(given[who])).map((who) => ({ who, text: String(given[who]), unit: unitOf(given[who]) }));
    if (!rows.length) return { unit: '', problem: 'nobody names the unit of this temperature' };
    const strange = rows.find((r) => !r.unit);
    if (strange) return { unit: '', problem: SAYS[strange.who] + ' names the unit ' + strange.text + ', which is no known unit of a temperature' };
    if (rows.some((r) => r.unit !== rows[0].unit)) return { unit: '', problem: 'the unit is not clear: ' + rows.map((r) => SAYS[r.who] + ' says ' + r.text).join(', ') };
    return { unit: rows[0].unit, problem: '' };
  }

  function toC(value, unit) {
    if (unit !== 'C' && unit !== 'F') throw new Error('a temperature is converted from C or F only');
    return unit === 'F' ? ((value - 32) * 5) / 9 : value;
  }

  /** Why this can be no reading of such a sensor, or ''. */
  function valueProblem(id, value_c) {
    if (typeof value_c !== 'number' || !Number.isFinite(value_c)) return 'the value is no number';
    const range = RANGE_C[id];
    return range && (value_c < range[0] || value_c > range[1]) ? value_c.toFixed(1) + ' °C is outside ' + range[0] + ' to ' + range[1] + ' °C, so it is no reading' : '';
  }

  return { RANGE_C, unitOf, temperatureUnit, toC, valueProblem };
});
