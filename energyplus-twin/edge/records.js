// What the service remembers over a restart, and what people asked for: orders, configuration, state and audit. It switches nothing.
'use strict';

const core = require('./sequence_core.js');

const KEYS = { state: 'energyplus-twin/edge/state', config: 'energyplus-twin/edge/config', status: 'energyplus-twin/edge/status', values: 'energyplus-twin/edge/values', audit: 'energyplus-twin/edge/audit', stop: 'energyplus-twin/edge/stop', enable: 'energyplus-twin/edge/enable', hold: 'energyplus-twin/edge/hold', reset: 'energyplus-twin/edge/reset', orders_audit: 'energyplus-twin/edge/orders-audit', claim: 'energyplus-twin/edge/claim', order: 'energyplus-twin/edge/order' };
const TAKEOVER_MS = 150000; // another instance that worked within this time is alive
const AUDIT_ROWS = 200;

function createRecords({ clock, store, log = () => {}, defaults }, instance) {
  const empty = () => ({ ...core.fresh(), instance: null, claimed_at: null, command: null, failures: 0, lockout: '', lockout_at: null, configured: null, counts: { ticks: 0, missed: 0 } });
  /** What the operators asked for, for one revision of the configuration. `enable` is what counts now: see the head of this file. */
  async function orders(revision) {
    const grant = await store.get(KEYS.enable);
    const hold = await store.get(KEYS.hold);
    const reset = await store.get(KEYS.reset);
    const stop = await store.get(KEYS.stop);
    const on = !!(grant && stop && stop.id && grant.over === stop.id && grant.revision === revision);
    return { enable: on ? { on, by: grant.by, at: grant.at } : { on, by: stop ? stop.by : '', at: stop ? stop.at : null }, stop, grant, hold: hold && hold.by ? hold : null, reset_at: reset ? reset.at : null };
  }
  const newId = () => clock.now().toString(36) + '-' + Math.random().toString(36).slice(2, 12) + Math.random().toString(36).slice(2, 12);
  /** Off, for good: every enable that exists or is under way is void from here on. */
  async function switchOff(by, why) {
    const stop = { id: newId(), by, at: clock.now(), why };
    await store.set(KEYS.stop, stop);
    return stop;
  }

  /** Configuration that can not be used is never half used: the service then only watches. */
  async function configuration() {
    const saved = (await store.get(KEYS.config)) || defaults || {};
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

  return { empty, orders, newId, switchOff, configuration, audit, claim, stillMine };
}

module.exports = { KEYS, AUDIT_ROWS, createRecords };
