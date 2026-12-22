// Lesson 10 service worker: lets the unchanged Lesson 5 Unity WebGL viewer run from Normal Framework.
//
// The Unity player polls "api/live" next to its index.html and expects the Lesson 5 Flask JSON.
// Normal Framework only serves static files there, so this worker answers those requests itself by
// reading the boptest-twin virtual points from the NF API (same origin) and mapping them to that JSON.
// It also adds Content-Encoding: gzip to Unity's .gz build files if the static server omits it.
//
// The player has no field for "no data": it would draw a missing number as 0. So when the zone or outdoor
// temperature is missing or stale, msg is null, the player keeps its last frame, and the control bar says
// how old that frame is. "telemetry" always carries the raw signed values with their status.
'use strict';

if (typeof importScripts === 'function') importScripts('twin_points.js');
const Points = typeof TwinPoints !== 'undefined' ? TwinPoints : require('./twin_points.js');

const bridge = { seq: 0, shown: null, last: null, binding: null };

function clock(hours) {
  const s = Math.round(hours * 3600);
  let day = Math.floor(s / 86400) % 365;
  const rest = s % 86400;
  const months = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];
  let m = 0;
  while (day >= months[m]) { day -= months[m]; m += 1; }
  return { month: m + 1, day: day + 1, hour: Math.floor(rest / 3600), minute: Math.floor((rest % 3600) / 60) };
}

/** Lesson 5 live message, or null when the player would have to invent a number. */
function liveMsg(v) {
  const get = (label) => Points.usable(v, label);
  const [zone, outdoor, time, step, heat] = ['bop_zone_temp_c', 'bop_outdoor_temp_c', 'bop_sim_time_h', 'bop_step_s', 'bop_floor_heat_w'].map(get);
  if ([zone, outdoor, time, step].includes(null) || step <= 0) return null;
  const c = clock(time);
  const pad = (n) => String(n).padStart(2, '0');
  const call = (label) => { const x = get(label); return x === null ? '' : x ? 'ON' : 'OFF'; };
  return {
    time: 'BOPTEST via NF ' + pad(c.month) + '-' + pad(c.day) + ' ' + pad(c.hour) + ':' + pad(c.minute),
    outdoor, names: ['ZONE ONE'], temps: [zone], surfNames: [], surfTemps: [], ...c, stepsPerHour: Math.round(3600 / step),
    // Without a heat reading the zone is left out of the load list, which the player shows as unknown.
    // The player wants a cooling number next to every heating number; telemetry.cooling says what it means.
    hvacNames: heat === null ? [] : ['ZONE ONE'], heatW: heat === null ? [] : [heat], coolW: heat === null ? [] : [0],
    cdlHeating: call('bop_cdl_heating'), cdlCooling: call('bop_cdl_cooling'), source: 'boptest',
  };
}

async function livePoll(getJson, now = Date.now()) {
  let selected = null;
  let error = null;
  try { selected = Points.select(await Points.readAll(getJson), bridge.binding); } catch (e) { error = String(e && e.message ? e.message : e); }
  const v = Points.view(selected, now, bridge.last);
  bridge.last = v;
  const msg = liveMsg(v);
  if (msg && bridge.shown !== v.at) { bridge.seq += 1; bridge.shown = v.at; }
  return {
    status: error ? 'failed' : v.status !== 'simulated' ? v.status : v.running ? 'running' : 'idle',
    source: 'boptest', seq: bridge.seq, msg, error,
    telemetry: {
      status: v.status, reason: v.reason, sample_id: v.sample_id, last_good_age_s: v.age_s,
      ingested_utc: v.at === null ? null : new Date(v.at).toISOString(), field_observed_utc: null, signals: v.signals,
      cooling: { value: null, status: 'unsupported', note: 'this plant has no cooling; not a measured zero' },
    },
  };
}

async function gz(request) {
  const r = await fetch(request);
  const url = new URL(request.url).pathname;
  if (!r.ok || r.headers.get('Content-Encoding')) return r;
  const bytes = new Uint8Array(await r.clone().arrayBuffer());
  if (bytes[0] !== 0x1f || bytes[1] !== 0x8b) return r; // already decompressed by the server or browser
  const plain = await new Response(new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip'))).arrayBuffer();
  const type = url.endsWith('.wasm.gz') ? 'application/wasm' : url.endsWith('.js.gz') ? 'application/javascript' : 'application/octet-stream';
  return new Response(plain, { headers: { 'Content-Type': type } });
}

if (typeof self !== 'undefined' && typeof importScripts === 'function') {
  const getJson = async (url) => {
    const r = await fetch(url, { cache: 'no-store' });
    if (!r.ok) throw new Error('NF points HTTP ' + r.status);
    return r.json();
  };
  const answer = async () => new Response(JSON.stringify(await livePoll(getJson)),
    { headers: { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' } });
  self.addEventListener('install', () => self.skipWaiting());
  self.addEventListener('activate', (e) => e.waitUntil(self.clients.claim()));
  self.addEventListener('message', (e) => {
    // The control bar sends the UUIDs that the hook reported for this site and equipment.
    if (e.data && e.data.type === 'twin-binding') { bridge.binding = e.data.binding; }
  });
  self.addEventListener('fetch', (event) => {
    const path = new URL(event.request.url).pathname;
    if (/\/api\/live(\/start|\/stop)?$/.test(path)) event.respondWith(answer());
    else if (path.includes('/Build/') && path.endsWith('.gz')) event.respondWith(gz(event.request));
  });
}

if (typeof module !== 'undefined') module.exports = { livePoll, liveMsg, bridge };
