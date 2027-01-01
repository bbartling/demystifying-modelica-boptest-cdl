// The unattended edge service: runs sequence_core once a minute and is the only program that owns the outputs. This file is the minute;
// records.js remembers, ownership.js holds and frees the outputs, operator_orders.js does what people ask for.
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
const { KEYS, AUDIT_ROWS, createRecords } = require('./records.js');
const { LEASE_S, createOwnership } = require('./ownership.js');
const { createOperator } = require('./operator_orders.js');
const { text, ok, no } = require('./gates.js');

const LOCKOUT_AFTER = 3; // failed commands in a row, then a person has to look
const WATCH_MS = 1000;
const WRITE_WITHIN_MS = 30000; // a minute that took longer than this to get here does not switch anything on
const FORMAT = 'edge-status/v1';
const VALUES = 'edge-values/v1';

function create(ports) {
  const { clock, store } = ports;
  const instance = ports.instance || Math.random().toString(36).slice(2, 12);
  const records = createRecords(ports, instance);
  const owner = createOwnership(ports, instance);
  const { empty, orders, configuration, audit, claim, stillMine } = records;
  const { switched, rolesOf, withPretend, outputsFor, approval, letGo, own, readAll } = owner;
  const operate = createOperator(ports, records, owner);
  let working = false;

  /** A device that can not be asked how it is, is no reason to stop. */
  const look = () => { try { return ports.health ? ports.health.look() : null; } catch (e) { return { at: clock.now(), state: 'unknown', text: text(e) }; } };
  /** The last look before an output goes on: still this instance, still switched on, and not too late. */
  async function mayWrite(now, asked, revision) {
    if (!(await stillMine())) throw new Error('another instance took over');
    const o = await orders(revision);
    if (!o.enable.on || o.stop.id !== asked.stop.id) throw new Error('the outputs were switched off meanwhile');
    if (clock.now() - now > WRITE_WITHIN_MS || clock.now() < now) throw new Error('this minute took too long to switch anything on');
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

  return { tick, watch, operate, instance };
}

module.exports = { create, KEYS, LEASE_S, AUDIT_ROWS };
