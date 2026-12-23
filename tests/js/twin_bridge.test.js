// Lesson 10 in-page bridge: Unity's api/live and Build/*.gz requests are handled in the page, with no service worker.
'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const zlib = require('node:zlib');
const BRIDGE = path.resolve(__dirname, '../../labs/tutorial10/nf_app/static/unity_bridge.js');
const PAGE = 'http://192.0.2.10:8090/api/v1/apps/static/boptest-twin/index.html';
const T0 = new Date().toISOString();

function page({ encoding = '', stored = null } = {}) {
  delete require.cache[require.resolve(BRIDGE)];
  const bridge = require(BRIDGE);
  const calls = [];
  const wasm = zlib.gzipSync(Buffer.from('\0asm-test-bytes'));
  const points = ['bop_zone_temp_c', 'bop_outdoor_temp_c', 'bop_sim_time_h', 'bop_step_s', 'bop_floor_heat_w', 'bop_running', 'bop_seq']
    .map((name, i) => ({ uuid: 'u-' + name, name, latestValue: { real: [20.5, 1.6, 385, 900, 6000, 1, 1][i], ts: T0 } }));
  const win = {
    location: { href: PAGE },
    localStorage: { getItem: (k) => (k === 'twin_binding' ? stored : null) },
    fetch: async (input) => {
      const url = String(typeof input === 'string' || input instanceof URL ? input : input.url);
      calls.push(url);
      if (url.includes('/api/v1/point/points')) return new Response(JSON.stringify({ points }), { headers: { 'Content-Type': 'application/json' } });
      if (url.endsWith('.gz')) return new Response(wasm, { headers: { 'Content-Type': 'application/octet-stream', ...(encoding ? { 'Content-Encoding': encoding } : {}) } });
      return new Response('plain ' + url);
    },
  };
  const getJson = async (url) => (await win.fetch(url, { cache: 'no-store' })).json();
  bridge.installFetch(win, getJson);
  return { win, calls, bridge };
}

test('api/live next to index.html is answered from the NF points, for string, URL and Request inputs', async () => {
  const { win, calls } = page();
  const base = 'http://192.0.2.10:8090/api/v1/apps/static/boptest-twin/';
  for (const input of [base + 'api/live', new URL(base + 'api/live'), new Request(base + 'api/live/start?mode=x'), 'api/live/stop']) {
    const r = await win.fetch(input);
    assert.equal(r.status, 200);
    assert.equal(r.headers.get('Content-Type'), 'application/json');
    const body = await r.json();
    assert.deepEqual([body.source, body.msg.temps, body.msg.outdoor], ['boptest', [20.5], 1.6]);
  }
  assert.ok(calls.every((u) => u.includes('/api/v1/point/points')), 'api/live never reached the network: ' + calls);
});

test('other requests pass straight through', async () => {
  const { win } = page();
  assert.equal(await (await win.fetch('/api/v1/apps')).text(), 'plain /api/v1/apps');
  assert.equal(await (await win.fetch('StreamingAssets/results_meta.json')).text(), 'plain StreamingAssets/results_meta.json');
});

test('Build/*.gz without Content-Encoding is decompressed and typed', async () => {
  const { win } = page();
  const r = await win.fetch('Build/webgl.wasm.gz');
  assert.equal(r.headers.get('Content-Type'), 'application/wasm');
  assert.equal(Buffer.from(await r.arrayBuffer()).toString(), '\0asm-test-bytes');
});

test('Build/*.gz that the browser already decompressed is left alone', async () => {
  const { win } = page({ encoding: 'gzip' });
  const r = await win.fetch('Build/webgl.framework.js.gz');
  assert.equal(r.headers.get('Content-Encoding'), 'gzip');
});

test('the binding comes from localStorage twin_binding, and window.TwinBinding wins', async () => {
  const stored = JSON.stringify({ points: { bop_zone_temp_c: 'someone-else' } });
  const { bridge } = page({ stored });
  global.localStorage = { getItem: (k) => (k === 'twin_binding' ? stored : null) };
  try {
    assert.deepEqual(bridge.binding(), { points: { bop_zone_temp_c: 'someone-else' } });
    global.window = { TwinBinding: { points: { bop_zone_temp_c: 'u-bop_zone_temp_c' } } };
    assert.deepEqual(bridge.binding(), { points: { bop_zone_temp_c: 'u-bop_zone_temp_c' } });
  } finally {
    delete global.localStorage;
    delete global.window;
  }
});
