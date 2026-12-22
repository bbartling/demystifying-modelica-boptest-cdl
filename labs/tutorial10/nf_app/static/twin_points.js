// Lesson 10: read the boptest-twin points from Normal Framework and say how good each value is.
// Used by the control bar (page) and by the service worker, so that both show the same thing.
//
// Every point of one sample is written with the same timestamp and bop_seq is written last. A value is
//   simulated    it belongs to the newest complete sample
//   stale        it is older than that sample, or the source stopped answering; value holds the last good number
//   unavailable  there is no usable value: missing, duplicate name, or no timestamp
// Nothing is filled in. A missing value is null.
'use strict';

const TwinPoints = (() => {
  const POINTS_URL = '/api/v1/point/points?layer=automation';
  const SAMPLE = ['bop_zone_temp_c', 'bop_outdoor_temp_c', 'bop_supply_water_c', 'bop_hp_power_w', 'bop_floor_heat_w',
    'bop_setpoint_c', 'bop_override_active', 'bop_baseline_setpoint_c', 'bop_cdl_heating', 'bop_cdl_cooling',
    'bop_next_heating', 'bop_next_cooling', 'bop_sim_time_h', 'bop_step_s'];
  const CONTROL = ['bop_running', 'bop_mode', 'bop_heat_setpoint_c']; // also written between samples
  const STALE_AFTER_S = 120; // a running model that gives no new sample for this long is called stale

  /** All automation points, over every page. */
  async function readAll(getJson, size = 200, maxPages = 100) {
    const all = [];
    let first = null;
    for (let page = 0; page < maxPages; page++) {
      const pts = (await getJson(POINTS_URL + '&page_size=' + size + '&page_offset=' + page * size)).points || [];
      if (page && pts.length && pts[0].uuid === first) break; // the server ignored the offset
      if (!page && pts.length) first = pts[0].uuid;
      all.push(...pts);
      if (pts.length < size) break;
    }
    return all;
  }

  function parse(point) {
    const lv = point.latestValue || {};
    const raw = ['double', 'real', 'int', 'value'].map((k) => lv[k]).find((x) => x !== undefined && x !== null && x !== '');
    const value = typeof raw === 'boolean' ? NaN : Number(raw);
    const at = Date.parse(lv.ts);
    return raw !== undefined && Number.isFinite(value) && Number.isFinite(at) ? { value, at } : null;
  }

  /** label -> {value, at} | null. With a binding only its UUIDs count; without one a duplicate name is unusable. */
  function select(points, binding) {
    const out = {};
    const byId = new Map(points.map((p) => [String(p.uuid), p]));
    for (const label of [...SAMPLE, ...CONTROL, 'bop_seq']) {
      if (binding && binding.points) {
        const p = byId.get(String(binding.points[label]));
        out[label] = p ? parse(p) : null;
      } else {
        const named = points.filter((p) => p.name === label);
        out[label] = named.length === 1 ? parse(named[0]) : null;
      }
    }
    return out;
  }

  /** Read state for display. last is the previous view, kept so that last good values survive a lost source. */
  function view(selected, now, last = null) {
    const seq = selected && selected.bop_seq;
    if (selected && seq && SAMPLE.some((k) => selected[k] && selected[k].at > seq.at + 2)) {
      if (last) return { ...last, updating: true, ...ages(last, now) }; // the next sample is being written
    }
    if (!seq) return lost(last, now, selected ? 'no complete sample in Normal Framework' : 'Normal Framework is not answering');
    const age = Math.max(0, (now - seq.at) / 1000);
    const running = Boolean(selected.bop_running && selected.bop_running.value);
    const old = running && age > STALE_AFTER_S;
    const signals = {};
    for (const k of [...SAMPLE, ...CONTROL]) {
      const p = selected[k];
      const keep = last && last.signals[k] && last.signals[k].value !== null ? last.signals[k] : null;
      if (!p) signals[k] = keep ? { ...keep, status: 'stale' } : { value: null, status: 'unavailable', at: null };
      else signals[k] = { value: p.value, status: old || (SAMPLE.includes(k) && Math.abs(p.at - seq.at) > 2) ? 'stale' : 'simulated', at: p.at };
    }
    const out = { status: old ? 'stale' : 'simulated', reason: old ? 'no new sample while the model is marked running' : '',
      running, sample_id: seq.value, at: seq.at, updating: false, signals };
    return { ...out, ...ages(out, now) };
  }

  function lost(last, now, reason) {
    if (!last || !last.signals || last.at === null) {
      return { status: 'unavailable', reason, running: false, sample_id: null, at: null, updating: false, age_s: null, signals: {} };
    }
    const signals = Object.fromEntries(Object.entries(last.signals).map(([k, s]) => [k, { ...s, status: s.value === null ? 'unavailable' : 'stale' }]));
    const out = { ...last, status: 'stale', reason, running: false, updating: false, signals };
    return { ...out, ...ages(out, now) };
  }

  function ages(v, now) {
    const age = (at) => (at === null || at === undefined ? null : Math.max(0, Math.round((now - at) / 1000)));
    return { age_s: age(v.at), signals: Object.fromEntries(Object.entries(v.signals).map(([k, s]) => [k, { ...s, age_s: age(s.at) }])) };
  }

  const usable = (v, label) => (v.signals[label] && v.signals[label].status === 'simulated' ? v.signals[label].value : null);

  return { readAll, select, view, usable, SAMPLE, CONTROL, STALE_AFTER_S };
})();

if (typeof module !== 'undefined') module.exports = TwinPoints;
