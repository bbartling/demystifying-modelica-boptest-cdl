// How the device is: free memory, load and temperature, read from the files that Linux keeps for this. No program is started for it.
//
// It only informs. Control goes on with little memory; an installation does not begin below LEAST_MB (deploy_nf.py has the same number).
// What can not be read is null and says why. It is never taken for good.
'use strict';

const LEAST_MB = 120; // available memory that has to be left for anything that is installed or updated
const WARN_MB = 180;

const number = (v) => (Number.isFinite(v) ? v : null);
function memory(text) {
  const kb = (name) => { const m = new RegExp('^' + name + ':\\s+(\\d+) kB', 'm').exec(text || ''); return m ? Number(m[1]) : null; };
  const mb = (v) => (v === null ? null : Math.round(v / 1024));
  return { available_mb: mb(kb('MemAvailable')), total_mb: mb(kb('MemTotal')), swap_used_mb: kb('SwapTotal') === null || kb('SwapFree') === null ? null : mb(kb('SwapTotal') - kb('SwapFree')) };
}

/** `read(path)` gives the text of a file. Without it the file system of this process is asked, which a platform may not allow. */
function createHealth({ clock, read, cores } = {}) {
  let file = read;
  let count = cores || null;
  let why = '';
  if (!file) {
    try {
      const fs = require('node:fs');
      file = (path) => fs.readFileSync(path, 'utf8');
      count = count || require('node:os').cpus().length || null;
    } catch (e) { why = 'this platform gives a hook no look at the device: ' + String((e && e.message) || e).slice(0, 120); }
  }
  const get = (path) => { try { return file(path); } catch (e) { why = why || 'could not be read: ' + String((e && e.message) || e).slice(0, 120); return null; } };
  return {
    look() {
      const at = clock.now();
      if (!file) return { at, available_mb: null, total_mb: null, swap_used_mb: null, load_1min: null, cores: null, temperature_c: null, process_mb: null, state: 'unknown', text: 'Not known: ' + why };
      why = '';
      const m = memory(get('/proc/meminfo'));
      const missing = why;
      const load = number(parseFloat((get('/proc/loadavg') || '').split(' ')[0]));
      const heat = number(parseInt(get('/sys/class/thermal/thermal_zone0/temp') || '', 10));
      let own = null;
      try { own = Math.round(process.memoryUsage().rss / 1048576); } catch { /* a platform without it */ }
      const state = m.available_mb === null ? 'unknown' : m.available_mb < LEAST_MB ? 'low' : m.available_mb < WARN_MB ? 'tight' : 'ok';
      const words = { unknown: 'Free memory is not known' + (missing ? ': ' + missing : ''), low: m.available_mb + ' MB free, less than the ' + LEAST_MB + ' MB that an installation needs', tight: m.available_mb + ' MB free. Enough, with little to spare', ok: m.available_mb + ' MB free' };
      return { at, ...m, load_1min: load, cores: count, temperature_c: heat === null ? null : Math.round(heat / 100) / 10, process_mb: own, state, text: words[state] };
    },
  };
}

module.exports = { createHealth, memory, LEAST_MB, WARN_MB };
