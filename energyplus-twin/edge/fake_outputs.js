// A made relay service for the simulated-house mode and for tests: commands with a lease, 16 priority slots and a read-back.
// It lives in this process and reaches nothing. Every answer says kind "simulated relay".
'use strict';

function createFakeOutputs({ clock, slot = 12 } = {}) {
  const arrays = { heat: Array(16).fill(null), cool: Array(16).fill(null) };
  const faults = {}; // tests: { read, write, extend, cancel, stuck }
  const writes = [];
  let command = null;
  let ids = 0;
  const release = () => { if (command) for (const role of command.roles) arrays[role][slot - 1] = null; command = null; };
  const lapse = () => { if (command && clock.now() >= command.until) release(); };
  const fail = (what) => { if (faults[what]) throw Object.assign(new Error(typeof faults[what] === 'string' ? faults[what] : 'made fault: ' + what), { code: 'communication' }); };
  const own = (id) => { lapse(); if (!command || command.id !== id) throw new Error('this command has ended'); };
  const read = async (role) => {
    lapse();
    fail('read');
    const at = arrays[role].findIndex((v) => v !== null);
    return { name: 'simulated ' + role + ' relay', object: role === 'heat' ? 'bo.1' : 'bo.2', device: 'simulated', array: [...arrays[role]], slot: at < 0 ? null : at + 1, present: at < 0 ? 0 : arrays[role][at], at: clock.now() };
  };
  return {
    kind: 'simulated relay', slot, allowed: true, arrays, faults, writes,
    start: async (seconds) => { lapse(); fail('start'); if (command) return null; command = { id: 'sim-' + (++ids), until: clock.now() + seconds * 1000, roles: new Set() }; return command.id; },
    extend: async (id, until) => { lapse(); fail('extend'); if (!command || command.id !== id) return false; command.until = until; return true; },
    cancel: async (id) => { fail('cancel'); lapse(); if (command && command.id === id) release(); },
    holders: async () => { lapse(); fail('holders'); return command ? [command.id] : []; },
    write: async (id, role) => { own(id); fail('write'); writes.push(role); command.roles.add(role); if (!faults.stuck) arrays[role][slot - 1] = 1; },
    clear: async (id, role) => { own(id); fail('clear'); command.roles.delete(role); arrays[role][slot - 1] = null; },
    read,
    settle: read,
  };
}

if (typeof module === 'object' && module.exports) module.exports = { createFakeOutputs };
else globalThis.FakeOutputs = { createFakeOutputs };
