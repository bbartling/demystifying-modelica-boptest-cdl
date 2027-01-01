// What a person may ask for: status, enable, disable, reset, hold, resume, configure.
'use strict';

const core = require('./sequence_core.js');
const cdl = require('../controller/thermostat_core.js');
const { KEYS } = require('./records.js');
const { text } = require('./gates.js');

function createOperator({ clock, store }, { empty, orders, newId, switchOff, configuration, audit }, { rolesOf, outputsFor, release }) {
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

  return operate;
}

module.exports = { createOperator };
