// The unattended edge service: runs sequence_core once a minute and is the only program that owns the outputs.
//
// It gets its surroundings as ports, so the same code runs under Normal Framework, against the simulator and in tests:
//   clock.now(), store.get(key) / store.set(key, value)          kept across restarts
//   inputs.zone(), inputs.telemetry()                            measured values, reads only
//   outputs                                                      null in shadow mode: then there is nothing to write with
//   twin.push(readings)                                          after the control work, and never needed for it
//   bench.step(...)                                              bench mode: the simulated house
//   log(event)
// Each stored key has one writer, because the store has no compare-and-swap: a minute writes state, status and audit; an operator writes
// orders, configuration and the orders' own audit. A command id is only used by the instance that started it, so the unique name of the
// command at the platform decides between two instances, and an id of an instance that was replaced has ended when it is used late.
// Order of a tick: claim the minute, read, own the outputs, decide, turn off, turn on, read back, store, then tell the twin.
'use strict';

const core = require('./sequence_core.js');

const KEYS = { state: 'energyplus-twin/edge/state', config: 'energyplus-twin/edge/config', status: 'energyplus-twin/edge/status', audit: 'energyplus-twin/edge/audit', orders: 'energyplus-twin/edge/orders', orders_audit: 'energyplus-twin/edge/orders-audit' };
const LEASE_S = 150; // the platform releases the outputs by itself when nothing renewed them for this long: two missed minutes
const TAKEOVER_MS = 150000; // another instance that worked within this time is alive
const LOCKOUT_AFTER = 3; // failed commands in a row, then a person has to look
const AUDIT_ROWS = 200;
const WRITE_WITHIN_MS = 30000; // a minute that took longer than this to get here does not switch anything on
const FORMAT = 'edge-status/v1';

const text = (e) => String((e && e.message) || e).slice(0, 300);
const ok = (code, t) => ({ ok: true, code, text: t });
const no = (code, t) => ({ ok: false, code, text: t });

function create(ports) {
  const { clock, store, log = () => {} } = ports;
  const instance = ports.instance || Math.random().toString(36).slice(2, 12);
  let working = false;

  const empty = () => ({ ...core.fresh(), instance: null, claimed_at: null, command: null, failures: 0, lockout: '', lockout_at: null, configured: null, counts: { ticks: 0, missed: 0 } });
  const NO_ORDERS = { enable: { on: false, by: '', at: null }, hold: null, reset_at: null, configured: null };
  const orders = async () => ({ ...NO_ORDERS, ...((await store.get(KEYS.orders)) || {}) });

  /** Configuration that can not be used is never half used: the service then only watches. */
  async function configuration() {
    const saved = (await store.get(KEYS.config)) || ports.defaults || {};
    const wrong = core.problems(saved);
    return wrong.length ? { config: { ...saved, mode: 'shadow', limits: {}, schedule: [], tz: 'UTC' }, wrong } : { config: { mode: 'shadow', ...saved }, wrong };
  }

  async function audit(rows, key = KEYS.audit) {
    if (!rows.length) return;
    rows.forEach((r) => log({ edge_audit: r }));
    const old = (await store.get(key)) || [];
    await store.set(key, [...old, ...rows].slice(-AUDIT_ROWS));
  }

  /** Nobody else may work on this minute, and only one instance works at all. */
  async function claim(state, now) {
    const tick = core.tickOf(now);
    const other = state.instance && state.instance !== instance;
    if (other && now - state.claimed_at < TAKEOVER_MS && now >= state.claimed_at) return { why: 'standby', text: 'Another instance of this service works. This one waits' };
    if (!other && state.tick !== null && tick === state.tick) return { why: 'duplicate', text: 'This minute was already done' };
    const back = state.tick !== null && tick < state.tick;
    const missed = state.tick !== null && !back ? tick - state.tick - 1 : 0;
    const early = (at) => ({ heat: at.heat === null ? null : Math.min(at.heat, now), cool: at.cool === null ? null : Math.min(at.cool, now) }); // after a clock that was ahead
    const claimed = { ...state, on_at: early(state.on_at), off_at: early(state.off_at), instance, tick, claimed_at: now, counts: { ...state.counts, ticks: state.counts.ticks + 1, missed: state.counts.missed + missed } };
    await store.set(KEYS.state, claimed);
    const seen = await store.get(KEYS.state); // the store has no compare-and-swap, so look who won
    if (!seen || seen.instance !== instance) return { why: 'standby', text: 'Another instance took over in the same moment' };
    if (other && claimed.command) { // its lease ends by itself; until then the platform gives us none
      return { state: { ...core.ROLES.reduce((s, role) => core.confirm(s, role, false, now), claimed), command: null }, missed, back, took: true };
    }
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
    if (!config.schedule || !config.schedule.length) return no('no_schedule', 'A real output needs a schedule');
    if (!config.zone || !config.heat || !config.cool) return no('not_approved', 'The review names no sensor, heating output and cooling output');
    return ok('approved', 'Reviewed by ' + a.by + ', valid until ' + a.valid_until);
  }

  /** The last look before an output goes on: still this instance, still switched on, and not too late. */
  async function mayWrite(now, enabledAt) {
    if (!(await stillMine())) throw new Error('another instance took over');
    const o = await orders();
    if (!o.enable.on || o.enable.at !== enabledAt) throw new Error('the outputs were switched off meanwhile');
    if (clock.now() - now > WRITE_WITHIN_MS || clock.now() < now) throw new Error('this minute took too long to switch anything on');
  }

  async function letGo(state, outputs, now, why, rows) {
    if (state.command) {
      try {
        await outputs.cancel(state.command.id);
        rows.push({ at: now, what: 'released', why });
        state = { ...state, command: null };
      } catch (e) {
        rows.push({ at: now, what: 'release failed', why: text(e) });
        // The lease ends it. Until then the command is remembered, so that the next minute tries again.
        if (now >= state.command.until) state = { ...state, command: null };
      }
    }
    if (!state.command) for (const role of core.ROLES) state = core.confirm(state, role, false, now);
    return state;
  }

  async function own(state, outputs, now) {
    if (state.command) {
      try {
        const until = now + LEASE_S * 1000;
        if (await outputs.extend(state.command.id, until)) return { state: { ...state, command: { ...state.command, until } }, gate: ok('owner', 'This service holds the outputs') };
      } catch (e) {
        return { state, gate: no('renewal_failed', 'The lease was not renewed: ' + text(e)), lost: true };
      }
      for (const role of core.ROLES) state = core.confirm(state, role, false, now); // it had ended, so the platform took everything back
      state = { ...state, command: null };
    }
    try {
      const got = await outputs.start(LEASE_S);
      if (!got) return { state, gate: no('other_owner', 'Another program holds the outputs. It is left alone') };
      return { state: { ...state, command: { id: got, until: now + LEASE_S * 1000 } }, gate: ok('owner', 'This service holds the outputs') };
    } catch (e) {
      return { state, gate: no('platform', 'The platform gave no ownership: ' + text(e)) };
    }
  }

  async function readAll(outputs, state) {
    const relays = {};
    for (const role of core.ROLES) {
      relays[role] = await outputs.read(role).catch((e) => ({ problem: text(e), code: e.code || 'communication' }));
      relays[role].holding = !!state.command && state.on[role];
    }
    return relays;
  }

  async function tick() {
    if (working) return { ok: true, skipped: 'busy' };
    working = true;
    try {
      return await work();
    } finally {
      working = false;
    }
  }

  async function work() {
    const now = clock.now();
    const rows = [];
    const { config, wrong } = await configuration();
    const saved = await store.get(KEYS.state);
    const before = { ...empty(), ...(saved || { off_at: { heat: now, cool: now } }) }; // no memory: the equipment may have stopped just now
    const asked = await orders();
    const mine = await claim(before, now);
    if (!mine.state) return { ok: true, skipped: mine.why, text: mine.text };
    let state = mine.state;
    if (mine.took) rows.push({ at: now, what: 'took over', why: 'the instance before was silent' });
    if (mine.missed) rows.push({ at: now, what: 'minutes missed', why: String(mine.missed) + '. They are not made up for' });

    const mode = config.mode;
    state = { ...state, hold: asked.hold };
    if (state.lockout && asked.reset_at !== null && asked.reset_at > state.lockout_at) state = { ...state, lockout: '', failures: 0 };
    const outputs = mode === 'shadow' ? null : mode === 'bench' ? ports.fakeOutputs : ports.outputs(config);
    // Left over from another mode: given back before anything else.
    const changed = state.configured !== asked.configured;
    if (state.command && (changed || state.command_mode !== mode)) state = await letGo(state, state.command_mode === 'bench' ? ports.fakeOutputs : ports.outputs(config), now, 'the configuration changed', rows);
    if (changed) state = { ...state, configured: asked.configured, off_at: { heat: now, cool: now } }; // perhaps other equipment, with a past nobody knows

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
        const got = await own(state, outputs, now);
        state = { ...got.state, command_mode: mode };
        authority = got.gate;
        if (got.lost) failed = got.gate.text;
      } else state = await letGo(state, outputs, now, (!enable.ok ? enable : !allowed.ok ? allowed : scheduler).text, rows);
      relays = await readAll(outputs, state);
    }

    let seen = core.step(state, { now, mode, zone, enable, approval: allowed, authority, scheduler, relays, ownSlot: outputs ? outputs.slot : null }, config);
    state = seen.state;
    if (outputs && state.command) {
      try {
        if (failed) throw new Error(failed);
        for (const role of core.ROLES) {
          if (state.on[role] && !seen.want[role]) {
            await outputs.clear(state.command.id, role);
            const after = await outputs.settle(role, false);
            relays[role] = { ...after, holding: false };
            if (core.occupied(after.array).includes(outputs.slot)) throw new Error(role + ' is still held after its release');
            state = core.confirm(state, role, false, now);
            rows.push({ at: now, what: role + ' off', why: (seen.block[role] || {}).text || '' });
          }
        }
        for (const role of core.ROLES) {
          if (!state.on[role] && seen.want[role]) {
            await mayWrite(now, asked.enable.at);
            await outputs.write(state.command.id, role);
            state = core.confirm(state, role, true, now); // from here on it may be on, whatever the read-back says
            const after = await outputs.settle(role, true);
            relays[role] = { ...after, holding: true };
            if (after.present !== 1) throw new Error(role + ' was accepted, and the output does not read back active');
            state = { ...state, failures: 0 };
            rows.push({ at: now, what: role + ' on', why: 'zone ' + zone.value_c.toFixed(2) + ' °C' });
          }
        }
      } catch (e) {
        failed = failed || text(e);
        state = await letGo(state, outputs, now, failed, rows);
        const failures = state.failures + 1;
        state = { ...state, failures, lockout: failures >= LOCKOUT_AFTER ? failures + ' commands in a row failed (' + failed + '). Look at the equipment, then reset' : '', lockout_at: failures >= LOCKOUT_AFTER ? now : state.lockout_at };
        if (state.lockout) rows.push({ at: now, what: 'locked out', why: state.lockout });
        relays = await readAll(outputs, state);
        const denied = no('command_failed', failed);
        seen = { ...core.step(state, { now, mode, zone, enable, approval: allowed, authority: denied, scheduler, relays, ownSlot: outputs.slot }, config), call: seen.call };
      }
    }
    if (bench && !bench.error) await ports.bench.write(bench.run, seen.call, seen.setpoints).catch((e) => rows.push({ at: now, what: 'simulated house not written', why: text(e) }));

    const status = {
      format: FORMAT, mode, instance, tick: state.tick, tick_at: now, done_at: clock.now(), counts: state.counts, config_problems: wrong,
      setpoints: seen.setpoints, zone: { ...zone, value_c: zone.value_c === undefined ? null : zone.value_c }, call: seen.call, want: seen.want, on: state.on, steps: seen.steps, block: seen.block,
      relays: relays && { kind: outputs ? outputs.kind : 'read only', slot: outputs ? outputs.slot : null, ...relays }, lease_until: state.command ? state.command.until : null, enable: asked.enable, lockout: state.lockout,
      run: state.run || null, twin: state.twin || null,
    };
    // A restart in between leaves the claim of this minute and the command id: the outputs stay leased and the next minute goes on from there.
    if (await stillMine()) {
      await store.set(KEYS.state, state);
      await store.set(KEYS.status, status);
      await audit(rows);
    } else if (state.command) { // replaced while it worked: what it holds is given back, and what the other one stored stays
      await letGo(state, outputs, now, 'another instance took over', []);
      return { ok: true, skipped: 'standby', text: 'Another instance took over' };
    }

    if (ports.twin) { // last, so that a slow or absent twin delays nothing
      let twin;
      try {
        const readings = await ports.inputs.telemetry(config, { now, zone, relays, setpoints: seen.setpoints, mode });
        const answer = await ports.twin.push(readings);
        twin = { at: clock.now(), ok: answer.sent === 0 ? null : true, error: '', ...answer }; // null: nothing was sent, so nothing is known
      } catch (e) {
        twin = { ...(state.twin || {}), at: clock.now(), ok: false, error: text(e) };
      }
      status.twin = twin;
      if (await stillMine()) {
        await store.set(KEYS.state, { ...state, twin });
        await store.set(KEYS.status, status);
      }
    }
    return { ok: true, status };
  }

  /** What an operator may ask for. Every change says who asked, and none of them switches an output on: the next minute does. */
  async function operate(args) {
    const now = clock.now();
    const by = String(args.by || '').trim().slice(0, 80);
    const old = await orders();
    const { config, wrong } = await configuration();
    const state = { ...empty(), ...((await store.get(KEYS.state)) || {}) };
    if (args.action === 'status') {
      const { twin_token: token, ...shown } = config;
      return { ok: true, status: await store.get(KEYS.status), config: { ...shown, ...(token ? { twin_token: 'set' } : {}) }, config_problems: wrong, ...old,
        audit: [...((await store.get(KEYS.audit)) || []), ...((await store.get(KEYS.orders_audit)) || [])].sort((a, b) => a.at - b.at) };
    }
    if (!by) throw new Error('by is required: who asks for this?');
    let next = old;
    const rows = [{ at: now, what: args.action, by }];
    // The id is only cancelled here. The next minute finds that it ended.
    const release = async (why) => { if (state.command) await letGo(state, state.command_mode === 'bench' ? ports.fakeOutputs : ports.outputs(config), now, why, rows); };
    if (args.action === 'enable') {
      if (config.mode === 'shadow') throw new Error('shadow mode has no outputs');
      if (state.lockout && !(old.reset_at > state.lockout_at)) throw new Error(state.lockout);
      next = { ...old, enable: { on: true, by, at: now } };
    } else if (args.action === 'disable') {
      next = { ...old, enable: { on: false, by, at: now } };
    } else if (args.action === 'reset') {
      next = { ...old, reset_at: now, enable: { on: false, by, at: now } };
    } else if (args.action === 'hold') {
      const heat = Number(args.heat_c);
      const cool = Number(args.cool_c);
      const hours = args.hours === undefined ? 2 : Number(args.hours);
      const why = core.pairProblem(heat, cool);
      if (why) throw new Error(why);
      if (!(hours > 0 && hours <= 24)) throw new Error('hours must be more than 0 and at most 24');
      next = { ...old, hold: { heat_c: heat, cool_c: cool, until: now + hours * 3600000, by } };
      rows[0].why = heat + ' / ' + cool + ' °C';
    } else if (args.action === 'resume') {
      next = { ...old, hold: null };
    } else if (args.action === 'configure') {
      const given = typeof args.config === 'string' ? JSON.parse(args.config) : args.config;
      const bad = given && typeof given === 'object' ? core.problems(given) : ['config is missing'];
      if (bad.length) throw new Error(bad.join('; '));
      next = { ...NO_ORDERS, enable: { on: false, by, at: now }, reset_at: old.reset_at, configured: now }; // another mode or terminal starts switched off
      await store.set(KEYS.orders, next); // first off, then the change
      await release('new configuration');
      await store.set(KEYS.config, given);
    } else throw new Error('unknown action ' + args.action);
    await store.set(KEYS.orders, next);
    if (args.action === 'disable' || args.action === 'reset') await release('switched off by ' + by); // off does not wait for the next minute
    await audit(rows, KEYS.orders_audit);
    return { ok: true, enable: next.enable, hold: next.hold };
  }

  return { tick, operate, instance };
}

module.exports = { create, KEYS, LEASE_S, WRITE_WITHIN_MS, TAKEOVER_MS, FORMAT, LOCKOUT_AFTER, AUDIT_ROWS };
