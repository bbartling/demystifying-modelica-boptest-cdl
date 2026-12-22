// Lesson 10 service worker: lets the unchanged Lesson 5 Unity WebGL viewer run from Normal Framework.
//
// The Unity player polls "api/live" next to its index.html and expects the Lesson 5 Flask JSON.
// Normal Framework only serves static files there, so this worker answers those requests itself by
// reading the boptest-twin virtual points from the NF API (same origin) and mapping them to that JSON.
// It also adds Content-Encoding: gzip to Unity's .gz build files if the static server omits it.
'use strict';

const APP = 'boptest-twin';
let seq = 0;
let lastKey = '';

self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', (e) => e.waitUntil(self.clients.claim()));

function number(latest) {
  if (!latest) return null;
  for (const k of ['double', 'real', 'int', 'value']) {
    if (latest[k] !== undefined && latest[k] !== null && Number.isFinite(Number(latest[k]))) return Number(latest[k]);
  }
  return null;
}

async function readPoints() {
  const found = {};
  for (let offset = 0; offset < 2000; offset += 200) {
    const r = await fetch(`/api/v1/point/points?layer=automation&page_size=200&page_offset=${offset}`, { cache: 'no-store' });
    if (!r.ok) throw new Error('NF points HTTP ' + r.status);
    const pts = (await r.json()).points || [];
    for (const p of pts) {
      const name = String(p.name || '');
      if (name.startsWith('bop_')) found[name] = number(p.latestValue);
    }
    if (pts.length < 200) break;
  }
  return found;
}

function clock(hours) {
  const s = Math.round((hours || 0) * 3600);
  let day = Math.floor(s / 86400);
  const rest = s % 86400;
  const months = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];
  let m = 0;
  while (day >= months[m]) { day -= months[m]; m += 1; }
  return { month: m + 1, day: day + 1, hour: Math.floor(rest / 3600), minute: Math.floor((rest % 3600) / 60) };
}

async function livePoll() {
  let body;
  try {
    const p = await readPoints();
    const key = JSON.stringify(p);
    if (key !== lastKey) { seq += 1; lastKey = key; }
    const c = clock(p.bop_sim_time_h);
    const pad = (n) => String(n).padStart(2, '0');
    const zone = p.bop_zone_temp_c == null ? 20 : p.bop_zone_temp_c;
    body = {
      status: p.bop_running ? 'running' : 'idle', source: 'boptest', seq,
      msg: {
        time: `BOPTEST via NF ${pad(c.month)}-${pad(c.day)} ${pad(c.hour)}:${pad(c.minute)}`,
        outdoor: p.bop_outdoor_temp_c == null ? 0 : p.bop_outdoor_temp_c,
        names: ['ZONE ONE'], temps: [zone], surfNames: [], surfTemps: [],
        ...c, stepsPerHour: 4,
        hvacNames: ['ZONE ONE'], heatW: [Math.max(p.bop_floor_heat_w || 0, 0)], coolW: [0],
        cdlHeating: p.bop_cdl_heating ? 'ON' : 'OFF', cdlCooling: p.bop_cdl_cooling ? 'ON' : 'OFF',
        source: 'boptest',
      },
    };
  } catch (e) {
    body = { status: 'failed', source: 'boptest', seq, msg: null, error: String(e) };
  }
  return new Response(JSON.stringify(body), { headers: { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' } });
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

self.addEventListener('fetch', (event) => {
  const path = new URL(event.request.url).pathname;
  if (path.endsWith('/api/live')) { event.respondWith(livePoll()); return; }
  if (path.endsWith('/api/live/start') || path.endsWith('/api/live/stop')) {
    event.respondWith(livePoll());
    return;
  }
  if (path.includes('/Build/') && path.endsWith('.gz')) event.respondWith(gz(event.request));
});
