// Who holds the outputs: take them with a lease, renew it, read them, and give them back with proof. Cooling without a relay is pretended here.
'use strict';

const core = require('./sequence_core.js');
const { KEYS } = require('./records.js');
const { text, ok, no } = require('./gates.js');

const LEASE_S = 150; // the platform releases the outputs by itself when nothing renewed them for this long: two missed minutes

function createOwnership(ports, instance) {
  const { clock, store } = ports;
  /** The state after an output was switched. `changed_at` is the moment after the write itself, so that a page can tell a measurement from before it. */
  const switched = (state, role, on, now) => {
    const next = core.confirm(state, role, on, now);
    return next === state ? state : { ...next, changed_at: { ...state.changed_at, [role]: clock.now() } };
  };
  const pretends = (config) => !!config.pretend_cooling && !config.cool;
  /** Equipment that only heats has no cooling output. It is not looked at, and a call for cooling moves nothing, not even the fan. */
  const heatsOnly = (config) => !!config.heat && !config.cool && !pretends(config);
  const rolesOf = (config) => [...(heatsOnly(config) ? ['heat'] : core.ROLES), ...(config.fan ? [core.FAN] : [])];
  /** When a lease may end at the latest: never after the review that allows it, also when this device dies in between. */
  const leaseEnd = (config, mode, from) => Math.min(from + LEASE_S * 1000, mode === 'field' ? Date.parse(config.approval.valid_until) : Infinity);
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

  /** The approval of a commissioning review: outputs, sensor and an end date. Checked at every tick, against what the platform says now. */
  function approval(config, now, outputs) {
    if (config.mode === 'bench') return ok('bench', 'Simulated house and simulated relays');
    if (!outputs.allowed) return no('field_disabled', 'Real outputs are switched off in this version');
    const a = config.approval;
    if (!a || !a.by || !a.valid_until) return no('not_approved', 'No commissioning review is stored');
    if (!(Date.parse(a.valid_until) > now)) return no('approval_expired', 'The commissioning review ended ' + a.valid_until);
    if (!config.zone || !config.heat) return no('not_approved', 'The review names no sensor and heating output');
    return ok('approved', 'Reviewed by ' + a.by + ', valid until ' + a.valid_until);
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
    if (!state.command) for (const role of new Set([...core.ROLES, ...roles])) state = switched(state, role, false, now);
    return state;
  }

  async function own(state, outputs, now, mode, config) {
    if (state.command) {
      try {
        const until = leaseEnd(config, mode, now);
        if (await outputs.extend(state.command.id, until)) return { state: { ...state, command: { ...state.command, until } }, gate: ok('owner', 'This service holds the outputs') };
      } catch (e) {
        return { state, gate: no('renewal_failed', 'The lease was not renewed: ' + text(e)), lost: true };
      }
      for (const role of rolesOf(config)) state = switched(state, role, false, now); // it had ended, so the platform took everything back
      state = { ...state, command: null };
    }
    try {
      const seconds = Math.floor((leaseEnd(config, mode, clock.now()) - clock.now()) / 1000);
      if (seconds < 1) return { state, gate: no('approval_expired', 'The commissioning review ends now') };
      const got = await outputs.start(seconds);
      if (!got) return { state, gate: no('other_owner', 'Another program holds the outputs. It is left alone') };
      const until = clock.now() + seconds * 1000;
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

  return { switched, rolesOf, pretends, withPretend, outputsFor, approval, release, letGo, own, readAll };
}

module.exports = { LEASE_S, createOwnership };
