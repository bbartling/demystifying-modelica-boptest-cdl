// The unattended edge service: runs sequence_core once a minute and is the only program that owns the outputs.
//
// It gets its surroundings as ports, so the same code runs under Normal Framework, against the simulator and in tests:
//   clock.now(), store.get(key) / store.set(key, value)          kept across restarts
//   inputs.zone(), inputs.telemetry()                            measured values, reads only
//   outputs                                                      null in shadow mode: then there is nothing to write with
//   health.look()                                                memory, load and temperature of the device; not needed
//   fieldOutputs                                                 true only in a program that is built with real outputs: said in the status
//   twin.push(readings), twin.answers()                          after the control work, and never needed for it: set and get of EnergyPlus
//   bench.step(...)                                              bench mode: the simulated house
//   log(event)
// The store has no compare-and-swap, so nobody writes back what somebody else decided. A minute writes state, status and audit. Each kind of
// order has a record of its own: a stop, an enable, a hold, a reset, the configuration. A command id is only used by the instance that started it, so the unique name of the
// command at the platform decides between two instances, and an id of an instance that was replaced has ended when it is used late.
// Order of a tick: claim the minute, read, own the outputs, decide, turn off, turn on, read back, store, then tell the twin.
// Between two minutes, watch() looks every second for a new order of a person and then does the same work at once, in the same instance.
// A linked fan relay goes on before heating or cooling and off after it. Cooling without a relay can be pretended: nothing is written for it.
//
// Why a stop is final. A minute stores the id of its command (claim) and only then looks whether the outputs are still switched on. A stop
// stores "off" and only then reads that id. So either the minute sees "off" and writes nothing, or the stop finds the id and ends the command
// at the platform, which refuses every later write with it. This holds for any number of instances and for a write that is under way. The stop
// then asks the platform whether the command is gone and reads both outputs. Only that is called confirmed.
//
// Why nothing switches on again behind a stop. Every stop has an id that is never used twice. An enable names the stop that it lifts and the
// configuration it was given for, and counts only while both are the newest. So an enable that was asked for before a stop has no effect, however
// late it lands, and a hold or a reset can not bring one back. A record that is lost reads as off.
'use strict';

const core = require('./sequence_core.js');
const cdl = require('../controller/thermostat_core.js');

const KEYS = { state: 'energyplus-twin/edge/state', config: 'energyplus-twin/edge/config', status: 'energyplus-twin/edge/status', values: 'energyplus-twin/edge/values', audit: 'energyplus-twin/edge/audit', stop: 'energyplus-twin/edge/stop', enable: 'energyplus-twin/edge/enable', hold: 'energyplus-twin/edge/hold', reset: 'energyplus-twin/edge/reset', orders_audit: 'energyplus-twin/edge/orders-audit', claim: 'energyplus-twin/edge/claim', order: 'energyplus-twin/edge/order' };
const LEASE_S = 150; // the platform releases the outputs by itself when nothing renewed them for this long: two missed minutes
const TAKEOVER_MS = 150000; // another instance that worked within this time is alive
const LOCKOUT_AFTER = 3; // failed commands in a row, then a person has to look
const AUDIT_ROWS = 200;
const WATCH_MS = 1000;
const WRITE_WITHIN_MS = 30000; // a minute that took longer than this to get here does not switch anything on
const FORMAT = 'edge-status/v1';
const VALUES = 'edge-values/v1';

const text = (e) => String((e && e.message) || e).slice(0, 300);
const ok = (code, t) => ({ ok: true, code, text: t });
const no = (code, t) => ({ ok: false, code, text: t });

function create(ports) {
  const { clock, store, log = () => {} } = ports;
  const instance = ports.instance || Math.random().toString(36).slice(2, 12);
  let working = false;

  const empty = () => ({ ...core.fresh(), instance: null, claimed_at: null, command: null, failures: 0, lockout: '', lockout_at: null, configured: null, counts: { ticks: 0, missed: 0 } });
  /** The state after an output was switched. `changed_at` is the moment after the write itself, so that a page can tell a measurement from before it. */
  const switched = (state, role, on, now) => {
    const next = core.confirm(state, role, on, now);
    return next === state ? state : { ...next, changed_at: { ...state.changed_at, [role]: clock.now() } };
  };
  const rolesOf = (config) => (config.fan ? [...core.ROLES, core.FAN] : core.ROLES);
  const pretends = (config) => !!config.pretend_cooling && !config.cool;
  /** The outputs, with a cooling that exists only here. Everything that is read of it says so. */
  function withPretend(outputs, config, state) {
    if (!outputs || !pretends(config)) return outputs;
    let on = !!state.command && state.on.cool;
    const shown = async () => ({ name: 'pretend cooling', object: null, device: 'none', pretend: true, array: Array(16).fill(null), slot: null, present: on ? 1 : 0, at: clock.now() });
    const mine = (role) => role === 'cool';
    return { ...outputs, read: (role) => (mine(role) ? shown() : outputs.read(role)), settle: (role, to) => (mine(role) ? shown() : outputs.settle(role, to)),
      write: async (id, role) => { if (mine(role)) on = true; else await outputs.write(id, role); }, clear: async (id, role) => { if (mine(role)) on = false; else await outputs.clear(id, role); },
      cancel: async (id) => { on = false; await outputs.cancel(id); } };
  }
  const outputsFor = (mode, config) => (mode === 'bench' ? ports.fakeOutputs : ports.outputs(config));

  /** What the operators asked for, for one revision of the configuration. `enable` is what counts now: see the head of this file. */
  async function orders(revision) {
    const grant = await store.get(KEYS.enable);
    const hold = await store.get(KEYS.hold);
    const reset = await store.get(KEYS.reset);
    const stop = await store.get(KEYS.stop);
    const on = !!(grant && stop && stop.id && grant.over === stop.id && grant.revision === revision);
    return { enable: on ? { on, by: grant.by, at: grant.at } : { on, by: stop ? stop.by : '', at: stop ? stop.at : null }, stop, grant, hold: hold && hold.by ? hold : null, reset_at: reset ? reset.at : null };
  }
  /** A device that can not be asked how it is, is no reason to stop. */
  const look = () => { try { return ports.health ? ports.health.look() : null; } catch (e) { return { at: clock.now(), state: 'unknown', text: text(e) }; } };
  const newId = () => clock.now().toString(36) + '-' + Math.random().toString(36).slice(2, 12) + Math.random().toString(36).slice(2, 12);
  /** Off, for good: every enable that exists or is under way is void from here on. */
  async function switchOff(by, why) {
    const stop = { id: newId(), by, at: clock.now(), why };
    await store.set(KEYS.stop, stop);
    return stop;
  }

  /** Configuration that can not be used is never half used: the service then only watches. */
  async function configuration() {
    const saved = (await store.get(KEYS.config)) || ports.defaults || {};
    const wrong = core.problems(saved);
    return wrong.length ? { config: { ...saved, mode: 'shadow', limits: {}, schedule: [], tz: 'UTC' }, wrong, revision: saved.revision || null } : { config: { mode: 'shadow', ...saved }, wrong, revision: saved.revision || null };
  }

  async function audit(rows, key = KEYS.audit) {
    if (!rows.length) return;
    rows.forEach((r) => log({ edge_audit: r }));
    const old = (await store.get(key)) || [];
    await store.set(key, [...old, ...rows].slice(-AUDIT_ROWS));
  }

  /** Nobody else may work on this minute, and only one instance works at all. */
  async function claim(state, now, again) {
    const tick = core.tickOf(now);
    const other = state.instance && state.instance !== instance;
    if (other && now - state.claimed_at < TAKEOVER_MS && now >= state.claimed_at) return { why: 'standby', text: 'Another instance of this service works. This one waits' };
    const same = !other && state.tick !== null && tick === state.tick;
    if (same && !again) return { why: 'duplicate', text: 'This minute was already done' };
    const back = state.tick !== null && tick < state.tick;
    const missed = state.tick !== null && !back && !same ? tick - state.tick - 1 : 0;
    const early = (at) => ({ heat: at.heat === null ? null : Math.min(at.heat, now), cool: at.cool === null ? null : Math.min(at.cool, now) }); // after a clock that was ahead
    const claimed = { ...state, on_at: early(state.on_at), off_at: early(state.off_at), instance, tick, claimed_at: now, counts: { ...state.counts, ticks: state.counts.ticks + (same ? 0 : 1), missed: state.counts.missed + missed } };
    await store.set(KEYS.state, claimed);
    const seen = await store.get(KEYS.state); // the store has no compare-and-swap, so look who won
    if (!seen || seen.instance !== instance) return { why: 'standby', text: 'Another instance took over in the same moment' };
    return { state: claimed, missed, back, took: other };
  }

  const stillMine = async () => ((await store.get(KEYS.state)) || {}).instance === instance;

  /** The approval of a commissioning review: outputs, sensor and an end date. Checked at every tick, against what the platform says now. */
  function approval(config, now, outputs) {
    if (config.mode === 'bench') return ok('bench', 'Simulated house and simulated relays');
    if (!outputs.allowed) return no('field_disabled', 'Real outputs are switched off in this version');
    const a = config.approval;
    if (!a || !a.by || !a.valid_until) return no('not_approved', 'No commissioning review is stored');
    if (!(Date.parse(a.valid_until) > now)) return no('approval_expired', 'The commissioning review ended ' + a.valid_until);
    if (!config.zone || !config.heat || !(config.cool || pretends(config))) return no('not_approved', 'The review names no sensor, heating output and cooling output');
    return ok('approved', 'Reviewed by ' + a.by + ', valid until ' + a.valid_until);
  }

  /** The last look before an output goes on: still this instance, still switched on, and not too late. */
  async function mayWrite(now, asked, revision) {
    if (!(await stillMine())) throw new Error('another instance took over');
    const o = await orders(revision);
    if (!o.enable.on || o.stop.id !== asked.stop.id) throw new Error('the outputs were switched off meanwhile');
    if (clock.now() - now > WRITE_WITHIN_MS || clock.now() < now) throw new Error('this minute took too long to switch anything on');
  }

  /** End our commands and look at the outputs. `ended`: the platform says that none of them is active, so no write with them can land any more. */
  async function release(outputs, ids, until = null, roles = core.ROLES) {
    const seen = (state, words, more) => ({ state, at: clock.now(), text: words, ended: false, ...more });
    const lease = until ? ' The platform ends it by itself until ' + new Date(until).toISOString() : '';
    let failed = '';
    for (const id of ids) await outputs.cancel(id).catch((e) => { failed = text(e); });
    let holders;
    try { holders = await outputs.holders(); } catch (e) { return seen('unknown', 'Whether the command has ended could not be asked: ' + (failed || text(e)) + '.' + lease); }
    if (ids.some((id) => holders.includes(id))) return seen('unknown', 'The command could not be ended: ' + (failed || 'the platform still shows it') + '.' + lease);
    const relays = {};
    for (const role of roles) relays[role] = await outputs.settle(role, false).catch((e) => ({ problem: text(e), code: e.code || 'communication' }));
    const named = roles.filter((role) => relays[role].code !== 'not_approved'); // an output that was never reviewed was never written
    const unread = named.filter((role) => relays[role].problem || !Array.isArray(relays[role].array) || relays[role].array.length !== 16);
    if (unread.length) return seen('unknown', 'The command has ended. The ' + unread.join(' and ') + ' output could not be read, so nobody saw it go off', { ended: true });
    const blind = named.filter((role) => typeof relays[role].array[outputs.slot - 1] === 'string');
    if (blind.length) return seen('unknown', 'The command has ended. Slot ' + outputs.slot + ' of the ' + blind.join(' and ') + ' output could not be read, so nobody knows whether it is empty', { ended: true });
    const held = named.filter((role) => core.occupied(relays[role].array).includes(outputs.slot));
    if (held.length) {
      return holders.length ? seen('other_holder', 'Nothing of this service is active. Another program holds slot ' + outputs.slot + ' of the ' + held.join(' and ') + ' output', { ended: true })
        : seen('pending', 'The command has ended, and slot ' + outputs.slot + ' of the ' + held.join(' and ') + ' output is still in use', { ended: true });
    }
    const on = named.filter((role) => relays[role].present === 1);
    return seen('confirmed', 'Nothing of this service is active, and slot ' + outputs.slot + ' is empty' + (on.length ? '. The ' + on.join(' and ') + ' output still reads on: another slot or its default does that' : ''), { ended: true });
  }

  async function letGo(state, outputs, now, why, rows, config = {}) {
    const roles = rolesOf(config);
    if (state.command) {
      const got = await release(outputs, [state.command.id], state.command.until, roles);
      if (got.ended) {
        rows.push({ at: now, what: 'released', why: why + (got.state === 'confirmed' ? '' : '. ' + got.text) });
        state = { ...state, command: null };
      } else {
        rows.push({ at: now, what: 'release failed', why: got.text });
        // The lease ends it. Until then the command is remembered, so that the next minute tries again.
        if (now >= state.command.until) state = { ...state, command: null };
      }
      state = { ...state, release: got };
    } else if (state.release && state.release.state !== 'confirmed') state = { ...state, release: await release(outputs, [], null, roles) }; // look again
    if (!state.command) for (const role of roles) state = switched(state, role, false, now);
    return state;
  }

  async function own(state, outputs, now, mode, config) {
    if (state.command) {
      try {
        const until = now + LEASE_S * 1000;
        if (await outputs.extend(state.command.id, until)) return { state: { ...state, command: { ...state.command, until } }, gate: ok('owner', 'This service holds the outputs') };
      } catch (e) {
        return { state, gate: no('renewal_failed', 'The lease was not renewed: ' + text(e)), lost: true };
      }
      for (const role of rolesOf(config)) state = switched(state, role, false, now); // it had ended, so the platform took everything back
      state = { ...state, command: null };
    }
    try {
      const got = await outputs.start(LEASE_S);
      if (!got) return { state, gate: no('other_owner', 'Another program holds the outputs. It is left alone') };
      const until = clock.now() + LEASE_S * 1000;
      state = { ...state, command: { id: got, until }, release: null };
      try { // before the last look at the orders: a stop has to find it
        await store.set(KEYS.claim, { id: got, until, instance, mode, heat: config.heat, cool: config.cool, fan: config.fan });
      } catch (e) { return { state, gate: no('platform', 'The command could not be recorded: ' + text(e)), lost: true }; }
      return { state, gate: ok('owner', 'This service holds the outputs') };
    } catch (e) {
      return { state, gate: no('platform', 'The platform gave no ownership: ' + text(e)) };
    }
  }

  async function readAll(outputs, state, config) {
    const relays = {};
    for (const role of rolesOf(config)) {
      relays[role] = await outputs.read(role).catch((e) => ({ problem: text(e), code: e.code || 'communication' }));
      relays[role].holding = !!state.command && state.on[role];
    }
    return relays;
  }

  /** Look for a new order until `end`, and do it at once. The minute that runs already is done by its own tick. */
  async function watch(end, pause) {
    let last = JSON.stringify(await store.get(KEYS.order).catch(() => null));
    const before = ((await store.get(KEYS.status).catch(() => null)) || {}).tick_at || 0;
    const first = await store.get(KEYS.order).catch(() => null);
    if (first && first.at >= before) await tick({ again: true }); // came while the minute was at work
    while (clock.now() < end) {
      await pause(WATCH_MS);
      const is = JSON.stringify(await store.get(KEYS.order).catch(() => JSON.parse(last)));
      if (is === last) continue;
      last = is;
      await tick({ again: true });
    }
  }

  async function tick({ again = false } = {}) {
    if (working) return { ok: true, skipped: 'busy' };
    working = true;
    try {
      const done = await work(again);
      const waits = done.status && !done.status.lockout && core.ROLES.some((r) => done.status.call[r] && done.status.block[r] && done.status.block[r].code === 'interlock');
      return waits && done.status.on.heat === false && done.status.on.cool === false ? await work(true) : done; // the other output is off now, so this one need not wait for the next minute
    } finally {
      working = false;
    }
  }

  async function work(again) {
    const now = clock.now();
    const rows = [];
    const { config, wrong, revision } = await configuration();
    const saved = await store.get(KEYS.state);
    const before = { ...empty(), ...(saved || { off_at: { heat: now, cool: now } }) }; // no memory: the equipment may have stopped just now
    const asked = await orders(revision);
    const mine = await claim(before, now, again);
    if (!mine.state) return { ok: true, skipped: mine.why, text: mine.text };
    let state = mine.state;
    if (mine.took) rows.push({ at: now, what: 'took over', why: 'the instance before was silent' });
    if (mine.missed) rows.push({ at: now, what: 'minutes missed', why: String(mine.missed) + '. They are not made up for' });

    const mode = config.mode;
    state = { ...state, hold: asked.hold };
    if (state.lockout && asked.reset_at !== null && asked.reset_at > state.lockout_at) state = { ...state, lockout: '', failures: 0 };
    const outputs = mode === 'shadow' ? null : withPretend(mode === 'bench' ? ports.fakeOutputs : ports.outputs(config), config, state);
    if (mine.took) { // the instance before is silent, not certainly gone: end what it holds, so that a late write of it is refused
      const left = (await store.get(KEYS.claim)) || (state.command && { ...state.command, mode: state.command_mode, heat: config.heat, cool: config.cool, fan: config.fan });
      if (left) state = { ...(await letGo({ ...state, command: { id: left.id, until: left.until } }, outputsFor(left.mode, left), now, 'the instance before was silent', rows, left)), command: null };
      for (const role of rolesOf({ fan: config.fan || (left && left.fan) })) state = switched(state, role, false, now);
      if (left && left.wrote) state = { ...state, off_at: { ...state.off_at, [left.wrote]: Math.max(state.off_at[left.wrote] || 0, Math.min(now, left.until)) }, changed_at: { ...state.changed_at, [left.wrote]: clock.now() } }; // switched on perhaps, and never stored
    }
    // Left over from another mode: given back before anything else.
    const changed = state.configured !== revision;
    if (state.command && (changed || state.command_mode !== mode)) state = await letGo(state, outputsFor(state.command_mode, config), now, 'the configuration changed', rows, config);
    if (changed) state = { ...state, configured: revision, off_at: { heat: now, cool: now } }; // perhaps other equipment, with a past nobody knows

    const bench = mode === 'bench' ? await ports.bench.read(state.run).catch((e) => ({ error: text(e) })) : null;
    if (bench) state = { ...state, run: bench.run || null };
    // Bench and field never share a sensor: a failed real sensor is not replaced by the simulated one.
    const zone = bench ? { source: 'simulated house', name: 'zone_temp_c', value_c: bench.zone_c, at: bench.at, error: bench.error, code: 'simulation' }
      : await ports.inputs.zone(config).catch((e) => ({ source: 'measured', name: config.zone && config.zone.name, error: text(e), code: e.code || 'communication' }));

    const scheduler = mine.back ? no('clock_back', 'The clock of this device was set back. Outputs are released') : ok('heartbeat', 'Minute ' + mine.state.tick + (mine.missed ? ', ' + mine.missed + ' missed before it' : ''));
    const enable = wrong.length ? no('config', 'The configuration can not be used: ' + wrong[0])
      : state.lockout ? no('lockout', state.lockout) : asked.enable.on ? ok('enabled', 'Switched on by ' + asked.enable.by) : no('disabled', 'An operator has not switched the outputs on');
    const allowed = outputs ? approval(config, now, outputs) : no('shadow', 'Shadow mode');
    let authority = no('not_asked', 'Not needed while the outputs are not permitted');
    let relays = !outputs && ports.inputs.relays ? await ports.inputs.relays(config).catch(() => null) : null; // shadow mode shows them and can not write
    let failed = '';
    if (outputs) {
      if (enable.ok && allowed.ok && scheduler.ok) {
        const got = await own(state, outputs, now, mode, config);
        state = { ...got.state, command_mode: mode };
        authority = got.gate;
        if (got.lost) failed = got.gate.text;
      } else state = await letGo(state, outputs, now, (!enable.ok ? enable : !allowed.ok ? allowed : scheduler).text, rows, config);
      relays = await readAll(outputs, state, config);
      const fan = config.fan && core.terminalStep(relays.fan, outputs.slot);
      if (fan && fan.state !== 'ok' && authority.ok) authority = no('fan', 'No heating or cooling without the fan: ' + fan.text);
    }

    let seen = core.step(state, { now, mode, zone, enable, approval: allowed, authority, scheduler, relays, ownSlot: outputs ? outputs.slot : null }, config);
    state = seen.state;
    if (config.fan) seen.want.fan = seen.want.heat || seen.want.cool;
    if (outputs && state.command) {
      try {
        if (failed) throw new Error(failed);
        for (const role of rolesOf(config)) { // the fan last
          if (state.on[role] && !seen.want[role]) {
            await outputs.clear(state.command.id, role);
            const after = await outputs.settle(role, false);
            relays[role] = { ...after, holding: false };
            if (after.array[outputs.slot - 1] !== null) throw new Error(role + ' is still held after its release');
            state = switched(state, role, false, now);
            rows.push({ at: now, what: role + ' off', why: (seen.block[role] || {}).text || '' });
          }
        }
        for (const role of [...rolesOf(config)].reverse()) { // the fan first
          if (!state.on[role] && seen.want[role]) {
            await store.set(KEYS.claim, { id: state.command.id, until: state.command.until, instance, mode, heat: config.heat, cool: config.cool, fan: config.fan, wrote: role });
            await mayWrite(now, asked, revision);
            await outputs.write(state.command.id, role);
            state = switched(state, role, true, now); // from here on it may be on, whatever the read-back says
            const after = await outputs.settle(role, true);
            relays[role] = { ...after, holding: true };
            if (after.present !== 1) throw new Error(role + ' was accepted, and the output does not read back active');
            state = { ...state, failures: 0 };
            rows.push({ at: now, what: role + ' on', why: 'zone ' + zone.value_c.toFixed(2) + ' °C' });
          }
        }
      } catch (e) {
        failed = failed || text(e);
        state = await letGo(state, outputs, now, failed, rows, config);
        const failures = state.failures + 1;
        state = { ...state, failures, lockout: failures >= LOCKOUT_AFTER ? failures + ' commands in a row failed (' + failed + '). Look at the equipment, then reset' : '', lockout_at: failures >= LOCKOUT_AFTER ? now : state.lockout_at };
        if (state.lockout) rows.push({ at: now, what: 'locked out', why: state.lockout });
        relays = await readAll(outputs, state, config);
        const denied = no('command_failed', failed);
        seen = { ...core.step(state, { now, mode, zone, enable, approval: allowed, authority: denied, scheduler, relays, ownSlot: outputs.slot }, config), call: seen.call };
        if (config.fan) seen.want.fan = false;
      }
    }
    if (bench && !bench.error) await ports.bench.write(bench.run, seen.call, seen.setpoints).catch((e) => rows.push({ at: now, what: 'simulated house not written', why: text(e) }));

    const status = {
      format: FORMAT, mode, instance, tick: state.tick, tick_at: now, done_at: clock.now(), counts: state.counts, config_problems: wrong,
      setpoints: seen.setpoints, zone: { ...zone, value_c: zone.value_c === undefined ? null : zone.value_c }, call: seen.call, want: seen.want, on: state.on, steps: seen.steps, block: seen.block,
      relays: relays && { kind: outputs ? outputs.kind : 'read only', slot: outputs ? outputs.slot : null, ...relays }, changed_at: state.changed_at || null, lease_until: state.command ? state.command.until : null, release: state.release || null, enable: asked.enable, lockout: state.lockout,
      run: state.run || null, twin: state.twin || null, field_outputs: ports.fieldOutputs === true, health: look(),
    };
    // A restart in between leaves the claim of this minute and the command id: the outputs stay leased and the next minute goes on from there.
    if (await stillMine()) {
      await store.set(KEYS.state, state);
      await store.set(KEYS.status, status);
      await audit(rows);
    } else if (state.command) { // replaced while it worked: what it holds is given back, and what the other one stored stays
      await letGo(state, outputs, now, 'another instance took over', [], config);
      return { ok: true, skipped: 'standby', text: 'Another instance took over' };
    }

    // Everything for the page is stored here, so that it has to ask nobody else: what was measured, and what EnergyPlus said to it.
    let readings = null, unread = null;
    try { readings = await ports.inputs.telemetry(config, { now, zone, relays, setpoints: seen.setpoints, mode, call: seen.usable ? seen.call : null }); } catch (e) { unread = e; }
    const values = {};
    for (const r of readings || []) if (!values[r.point] || Date.parse(r.event) >= values[r.point].at) values[r.point] = { value: r.value, at: Date.parse(r.event), ...(r.source ? { source: r.source } : {}) };
    const show = async (said) => { if (await stillMine()) await store.set(KEYS.values, { format: VALUES, at: clock.now(), values, twin: said }); };
    const earlier = await store.get(KEYS.values).catch(() => null);
    await show((earlier && earlier.twin) || null); // with its own time, so the page knows how old it is
    if (ports.twin) { // last, so that a slow or absent twin delays nothing
      let twin;
      try {
        if (unread) throw unread;
        const answer = await ports.twin.push(Object.assign(readings.filter((r) => !r.local), { left_out: readings.left_out, rooms: readings.rooms, web_weather: readings.web_weather }));
        twin = { at: clock.now(), ok: answer.sent === 0 ? null : true, error: '', ...answer }; // null: nothing was sent, so nothing is known
      } catch (e) {
        twin = { ...(state.twin || {}), at: clock.now(), ok: false, error: text(e), ...(e.counts || {}) };
      }
      const said = twin.ok !== false && ports.twin.answers ? await ports.twin.answers().catch(() => null) : null;
      if (said) await show(said);
      status.twin = twin;
      if (await stillMine()) {
        await store.set(KEYS.state, { ...state, twin });
        await store.set(KEYS.status, status);
      }
    }
    return { ok: true, status };
  }

  /** After "off" is stored: end what any instance of this service holds, and say what is known about the outputs. */
  async function stop(state, config, why, rows) {
    const claim = await store.get(KEYS.claim);
    const ids = [...new Set([claim && claim.id, state.command && state.command.id].filter(Boolean))];
    const mode = claim ? claim.mode : state.command_mode || config.mode;
    if (mode !== 'bench' && mode !== 'field') return { state: 'confirmed', at: clock.now(), text: 'Shadow mode holds nothing', ended: true };
    const until = Math.max(0, claim ? claim.until : 0, state.command ? state.command.until : 0) || null;
    const got = await release(outputsFor(mode, claim || config), ids, until, rolesOf(claim || config)).catch((e) => ({ state: 'unknown', at: clock.now(), text: text(e), ended: false }));
    rows.push({ at: clock.now(), what: got.state === 'confirmed' ? 'released' : 'release not confirmed', why: why + '. ' + got.text });
    return got;
  }

  /**
   * What an operator may ask for. Every change says who asked, and none of them switches an output on: the next minute does.
   * disable, reset and configure answer { enable, release }: the wish, which holds from now on, and what is known about the outputs. `ok` is
   * true only when both outputs were seen free. enable needs `stop`, the id of the stop that the status shows: whoever switches on has to know
   * what is lifted, and a request that was on its way when somebody stopped is refused.
   */
  async function operate(args) {
    const now = clock.now();
    const by = String(args.by || '').trim().slice(0, 80);
    const { config, wrong, revision } = await configuration();
    const old = await orders(revision);
    const state = { ...empty(), ...((await store.get(KEYS.state)) || {}) };
    if (args.action === 'status') {
      const { twin_token: token, ...shown } = config;
      return { ok: true, status: await store.get(KEYS.status), config: { ...shown, ...(token ? { twin_token: 'set' } : {}) }, config_problems: wrong, ...old,
        audit: [...((await store.get(KEYS.audit)) || []), ...((await store.get(KEYS.orders_audit)) || [])].sort((a, b) => a.at - b.at) };
    }
    if (!by) throw new Error('by is required: who asks for this?');
    const rows = [{ at: now, what: args.action, by }];
    let released = null;
    let more = {};
    if (args.action === 'enable') {
      if (config.mode === 'shadow') throw new Error('shadow mode has no outputs');
      if (state.lockout && !(old.reset_at > state.lockout_at)) throw new Error(state.lockout);
      if (!old.stop) { // a new device: nobody ever stopped it, and the next enable has something to name
        await switchOff('a new device', 'never switched on');
        throw new Error('nothing was switched on or off here before. Look at the status, then ask again');
      }
      if (!args.stop) throw new Error('stop is required: the id of the stop to lift, from the status');
      if (args.stop !== old.stop.id) throw new Error('another stop came meanwhile, by ' + old.stop.by + '. Look at the status, then ask again');
      await store.set(KEYS.enable, { by, at: now, over: args.stop, revision });
      const after = await orders(revision);
      if (!after.enable.on) more = { ok: false, text: 'Not switched on: a stop by ' + after.enable.by + ' came at the same moment' };
      if (more.text) rows[0].why = more.text;
    } else if (args.action === 'disable') {
      await switchOff(by, 'disable');
      released = await stop(state, config, 'switched off by ' + by, rows); // off does not wait for the next minute
    } else if (args.action === 'reset') {
      await switchOff(by, 'reset');
      await store.set(KEYS.reset, { at: now, by });
      released = await stop(state, config, 'switched off by ' + by, rows);
    } else if (args.action === 'hold') {
      // One setpoint, as the thermostat on the wall has it, stays until it is changed. A pair is for programs and ends by itself.
      const one = args.setpoint_c !== undefined;
      const pair = one ? cdl.effective(Number(args.setpoint_c)) : {};
      const heat = one ? pair.heat_c : Number(args.heat_c);
      const cool = one ? pair.cool_c : Number(args.cool_c);
      const hours = args.hours === undefined ? 2 : Number(args.hours);
      const why = core.pairProblem(heat, cool);
      if (why) throw new Error(why);
      if (!(hours > 0 && hours <= 24)) throw new Error('hours must be more than 0 and at most 24');
      await store.set(KEYS.hold, { heat_c: heat, cool_c: cool, until: one && args.hours === undefined ? null : now + hours * 3600000, by });
      rows[0].why = one ? Number(args.setpoint_c).toFixed(1) + ' °C' : heat + ' / ' + cool + ' °C';
    } else if (args.action === 'resume') {
      await store.set(KEYS.hold, {});
    } else if (args.action === 'configure') {
      const given = typeof args.config === 'string' ? JSON.parse(args.config) : args.config;
      const bad = given && typeof given === 'object' ? core.problems(given) : ['config is missing'];
      if (bad.length) throw new Error(bad.join('; '));
      await switchOff(by, 'configure'); // first off, then the change
      released = await stop(state, config, 'new configuration', rows);
      if (!released.ended || released.state === 'pending') { // the old points are still needed to see the outputs go off
        rows[0].why = 'refused: the old outputs are not let go';
        more = { configured: false, text: 'Switched off. The configuration was not changed, because the old outputs are not let go. Try again' };
      } else {
        await store.set(KEYS.config, { ...given, revision: newId() });
        await store.set(KEYS.hold, {});
        await switchOff(by, 'configure'); // and once more for whoever switched on in between: another mode or terminal starts switched off
        released = await stop(state, config, 'new configuration', rows);
        more = { configured: true };
      }
    } else throw new Error('unknown action ' + args.action);
    await audit(rows, KEYS.orders_audit);
    await store.set(KEYS.order, { id: newId(), at: now }); // whoever watches acts on it at once
    // A stop answers with itself: an enable that comes after it is a new decision of somebody else.
    const { enable, stop: last, hold } = await orders(revision).catch(() => old);
    return { ok: !released || released.state === 'confirmed', enable: released ? { on: false, by, at: now } : enable, stop: last, hold, ...(released ? { release: released } : {}), ...more };
  }

  return { tick, watch, operate, instance };
}

module.exports = { create, KEYS, LEASE_S, AUDIT_ROWS };
