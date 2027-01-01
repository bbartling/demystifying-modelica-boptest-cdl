// The unattended edge sequence: one decision a minute, as plain functions. No Normal Framework, BACnet, HTTP or clock in here.
//
//   step(state, input, config) -> { state, call, want, steps, block, setpoints }
//
// `want` is what the outputs should do. `steps` is the path from the setpoint to the terminal, for both outputs, and `block` its first
// step that stops an output that is called for. The thermostat itself is controller/thermostat_core.js, the one copy for all of them.
'use strict';

(function (root, factory) {
  const api = factory(typeof module === 'object' && module.exports ? require('../controller/thermostat_core.js') : root.ThermostatCore);
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.SequenceCore = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function (cdl) {
  const ROLES = ['heat', 'cool'];
  const FAN = 'fan'; // runs with either of them, where a fan relay is linked: on before and off after
  const OTHER = { heat: 'cool', cool: 'heat' };
  const MODES = ['shadow', 'bench', 'field'];
  const TICK_MS = 60000;
  const FUTURE_MS = 120000; // a reading this far ahead of our clock is not believed
  const LIMITS = { min_on_s: 180, min_off_s: 300, changeover_s: 600, sensor_max_age_s: 300, zone_low_c: 2, zone_high_c: 45 };
  const DEFAULTS = cdl.effective(cdl.SETPOINT_C); // 72 °F, heating from 71 and cooling from 73

  const idle = () => ({ heating: false, cooling: false });
  const fresh = () => ({ v: 1, tick: null, memory: idle(), on: { heat: false, cool: false }, on_at: { heat: null, cool: null }, off_at: { heat: null, cool: null }, hold: null });
  const finite = (x) => typeof x === 'number' && Number.isFinite(x);
  const minutes = (s) => (s >= 120 ? Math.round(s / 60) + ' min' : Math.round(s) + ' s');

  /** Weekday (0 = Sunday) and minute of the day at the building, for any zone and both clock changes. */
  function localTime(ms, tz) {
    const parts = new Intl.DateTimeFormat('en-US', { timeZone: tz, weekday: 'short', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' }).formatToParts(new Date(ms));
    const get = (type) => parts.find((p) => p.type === type).value;
    return { day: ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'].indexOf(get('weekday')), minute: Number(get('hour')) * 60 + Number(get('minute')) };
  }

  const pairProblem = (heat, cool) => (!finite(heat) || !finite(cool) ? 'a setpoint is not a number'
    : heat < cdl.LIMITS_C.low || cool > cdl.LIMITS_C.high || cool - heat < cdl.LIMITS_C.gap - 1e-6
      ? 'setpoints must stay from ' + cdl.LIMITS_C.low + ' to ' + cdl.LIMITS_C.high + ' °C, heating at least ' + cdl.LIMITS_C.gap + ' K below cooling' : '');

  /** Everything that is wrong with a configuration, in plain words. An empty list means that it can be used. */
  function problems(config) {
    const out = [];
    const c = config || {};
    if (!MODES.includes(c.mode || 'shadow')) out.push('mode must be shadow, bench or field');
    try { localTime(0, c.tz || 'UTC'); } catch { out.push('the time zone ' + c.tz + ' is not known'); }
    for (const [key, value] of Object.entries(c.limits || {})) {
      if (!(key in LIMITS)) out.push('unknown limit ' + key);
      else if (!finite(value) || value < 0) out.push(key + ' must be a number, 0 or more');
    }
    if (c.limits && finite(c.limits.sensor_max_age_s) && c.limits.sensor_max_age_s > 900) out.push('sensor_max_age_s must be at most 900');
    const rows = c.schedule || [];
    if (!Array.isArray(rows)) return [...out, 'schedule must be a list'];
    rows.forEach((r, i) => {
      const at = /^([01]\d|2[0-3]):([0-5]\d)$/.exec(r && r.at);
      if (!at) out.push('schedule row ' + (i + 1) + ': at must be a time such as 06:30');
      if (!r || !Array.isArray(r.days) || !r.days.length || r.days.some((d) => !Number.isInteger(d) || d < 0 || d > 6)) out.push('schedule row ' + (i + 1) + ': days are numbers from 0 (Sunday) to 6');
      const why = r ? pairProblem(r.heat_c, r.cool_c) : 'empty';
      if (why) out.push('schedule row ' + (i + 1) + ': ' + why);
    });
    return out;
  }

  /** A hold without an end stays until somebody changes it, as on every thermostat on a wall. */
  const holds = (hold, ms) => !!hold && (!hold.until || ms < hold.until);
  /** The setpoints in force: an operator's hold until it ends, else the newest schedule row, else the defaults. */
  function setpointsAt(ms, config, hold) {
    if (holds(hold, ms)) return { heat_c: hold.heat_c, cool_c: hold.cool_c, source: 'operator hold', until: hold.until || null };
    const rows = (config && config.schedule) || [];
    if (!rows.length) return { ...DEFAULTS, ...((config && config.setpoints) || {}), source: 'default' };
    const now = localTime(ms, (config && config.tz) || 'UTC');
    let best = null;
    for (const r of rows) {
      const [h, m] = r.at.split(':').map(Number);
      for (const day of r.days) {
        const ago = (((now.day - day) * 1440 + now.minute - (h * 60 + m)) % 10080 + 10080) % 10080;
        if (!best || ago < best.ago) best = { ago, r };
      }
    }
    return { heat_c: best.r.heat_c, cool_c: best.r.cool_c, source: 'schedule ' + best.r.at };
  }

  function sensorStep(zone, limits, now) {
    if (!zone) return { state: 'block', code: 'sensor_missing', text: 'No zone temperature source is set' };
    const at = zone.at === undefined ? null : zone.at;
    const base = { source: zone.source, name: zone.name, at };
    if (zone.error) return { ...base, state: 'block', code: zone.code || 'sensor_error', text: (zone.name || 'The sensor') + ': ' + zone.error };
    if (!finite(zone.value_c)) return { ...base, state: 'block', code: 'sensor_missing', text: 'The sensor gives no value' };
    if (!finite(at)) return { ...base, state: 'block', code: 'sensor_time', text: 'The reading has no time' };
    if (at - now > FUTURE_MS) return { ...base, state: 'block', code: 'sensor_time', text: 'The reading is ' + minutes((at - now) / 1000) + ' ahead of the clock of this device' };
    const age = Math.max(0, (now - at) / 1000);
    if (age > limits.sensor_max_age_s) return { ...base, state: 'block', code: 'sensor_stale', text: 'The reading is ' + minutes(age) + ' old, at most ' + minutes(limits.sensor_max_age_s) + ' is allowed' };
    if (zone.value_c < limits.zone_low_c || zone.value_c > limits.zone_high_c) return { ...base, state: 'block', code: 'sensor_range', text: zone.value_c.toFixed(1) + ' °C is outside ' + limits.zone_low_c + ' to ' + limits.zone_high_c + ' °C' };
    return { ...base, state: 'ok', code: 'sensor_ok', text: zone.value_c.toFixed(1) + ' °C, ' + minutes(age) + ' old', value_c: zone.value_c };
  }

  const occupied = (array) => (array || []).map((v, i) => (v === null || v === undefined ? 0 : i + 1)).filter(Boolean);

  /** Is the terminal free for us, and is it the approved one? relay = { problem, code, array, present, holding, slot, at, name, device } */
  function terminalStep(relay, ownSlot) {
    if (!relay) return { state: 'block', code: 'point_missing', text: 'No output point is set' };
    const base = { name: relay.name, device: relay.device, object: relay.object, at: relay.at };
    if (relay.problem) return { ...base, state: 'block', code: relay.code || 'point_error', text: relay.problem };
    if (!Array.isArray(relay.array) || relay.array.length !== 16) return { ...base, state: 'block', code: 'priority_missing', text: 'The output shows no priority array, so nobody can say who commands it' };
    const others = occupied(relay.array).filter((s) => !(relay.holding && s === ownSlot));
    if (!others.length) return { ...base, state: 'ok', code: 'priority_free', text: relay.holding ? 'Only our slot ' + ownSlot + ' is in use' : 'No slot is in use' };
    return others[0] < ownSlot
      ? { ...base, state: 'block', code: 'priority_higher', text: 'Slot ' + others[0] + ' commands this output and wins. It is left alone' }
      : { ...base, state: 'block', code: 'priority_occupied', text: 'Slot ' + others[0] + ' is in use by another program. It is left alone' };
  }

  /**
   * One minute. input = { now, mode, zone, enable, approval, authority, scheduler, relays }.
   * enable/approval/authority/scheduler = { ok, code, text } as the service found them. Shadow mode never wants an output.
   */
  function step(state, input, config) {
    const now = input.now;
    const limits = { ...LIMITS, ...((config && config.limits) || {}) };
    const next = { ...state, memory: { ...state.memory }, on: { ...state.on }, on_at: { ...state.on_at }, off_at: { ...state.off_at } };
    if (!holds(next.hold, now)) next.hold = null;
    const sp = setpointsAt(now, config, next.hold);
    const spWhy = pairProblem(sp.heat_c, sp.cool_c);
    const sensor = sensorStep(input.zone, limits, now);
    const usable = sensor.state === 'ok' && !spWhy;
    next.memory = usable ? cdl.thermostat(state.memory, sp.heat_c, sp.cool_c, sensor.value_c) : idle(); // a call never outlives its sensor
    if (next.memory.heating && next.memory.cooling) next.memory = idle();
    const call = { heat: next.memory.heating, cool: next.memory.cooling };

    const shared = [
      { id: 'setpoint', state: spWhy ? 'block' : 'ok', code: spWhy ? 'setpoint_bad' : 'setpoint_ok', text: spWhy || 'Heat to ' + sp.heat_c.toFixed(1) + ' °C, cool to ' + sp.cool_c.toFixed(1) + ' °C (' + sp.source + ')' },
      { id: 'sensor', ...sensor },
    ];
    const gate = (id, g) => ({ id, state: g.ok ? 'ok' : 'block', code: g.code, text: g.text });
    const want = { heat: false, cool: false };
    const steps = {};
    const block = {};
    for (const role of ROLES) {
      const word = role === 'heat' ? 'heating' : 'cooling';
      const edge = role === 'heat' ? sp.heat_c : sp.cool_c;
      const sign = role === 'heat' ? -1 : 1;
      const decision = call[role]
        ? { state: 'ok', code: 'call', text: 'Call for ' + word }
        : { state: 'idle', code: 'deadband', text: usable ? 'No call. It starts ' + (role === 'heat' ? 'below ' : 'above ') + (edge + sign * cdl.BAND_K).toFixed(1) + ' °C and stops ' + (role === 'heat' ? 'above ' : 'below ') + (edge - sign * cdl.BAND_K).toFixed(1) + ' °C' : 'No decision without a usable sensor and setpoint' };
      const rows = [...shared, { id: 'decision', ...decision }, gate('scheduler', input.scheduler)];
      if (input.mode === 'shadow') {
        rows.push({ id: 'permission', state: 'block', code: 'shadow', text: 'Shadow mode only watches. It has no way to write' });
      } else {
        rows.push(gate('permission', !input.enable.ok ? input.enable : input.approval), gate('owner', input.authority), { id: 'terminal', ...terminalStep(input.relays && input.relays[role], input.ownSlot) });
        // Protection of the equipment comes last: it may delay a start or a normal stop, and never delays a release for another reason.
        const free = rows.every((r) => r.state === 'ok' || r.id === 'decision');
        const since = (at) => (at === null ? Infinity : (now - at) / 1000);
        let timer = { state: 'ok', code: 'timer_ok', text: 'Minimum times are met' };
        if (free && state.on[role] && !call[role] && since(state.on_at[role]) < limits.min_on_s) {
          want[role] = true;
          timer = { state: 'ok', code: 'min_on', text: 'Stays on for at least ' + minutes(limits.min_on_s) };
        } else if (free && call[role]) {
          const wait = state.on[role] ? 0 : Math.max(limits.min_off_s - since(state.off_at[role]), limits.changeover_s - since(state.off_at[OTHER[role]]));
          if (!state.on[role] && state.on[OTHER[role]]) timer = { state: 'block', code: 'interlock', text: 'The other output has to be off first' };
          else if (wait > 0) timer = { state: 'block', code: 'min_off', text: 'Waits ' + minutes(wait) + ' more, to protect the equipment' };
          else want[role] = true;
        }
        rows.push({ id: 'timer', ...timer });
      }
      steps[role] = rows;
    }
    if (want.heat && want.cool) { // min_on of one and a call of the other: the running one goes on
      const keep = state.on.cool && !state.on.heat ? 'cool' : 'heat';
      want[OTHER[keep]] = false;
      Object.assign(steps[OTHER[keep]].find((r) => r.id === 'timer'), { state: 'block', code: 'interlock', text: 'The other output has to be off first' });
    }
    for (const role of ROLES) block[role] = want[role] ? null : steps[role].find((r) => r.state !== 'ok') || null;
    return { state: next, call, want, steps, block, setpoints: sp, usable };
  }

  /** The outputs as the device confirmed them. Times start here, not at the request. */
  function confirm(state, role, on, now) {
    if (state.on[role] === on) return state;
    return { ...state, on: { ...state.on, [role]: on }, on_at: { ...state.on_at, [role]: on ? now : state.on_at[role] }, off_at: { ...state.off_at, [role]: on ? state.off_at[role] : now } };
  }

  const tickOf = (ms) => Math.floor(ms / TICK_MS);

  return { ROLES, FAN, MODES, LIMITS, DEFAULTS, TICK_MS, fresh, problems, pairProblem, setpointsAt, localTime, occupied, terminalStep, step, confirm, tickOf };
});
