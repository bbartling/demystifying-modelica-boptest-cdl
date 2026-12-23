#!/usr/bin/env node
/** Headless WebGL screenshots (SwiftShader) for CI / cloud agents. */
import crypto from 'node:crypto';
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { chromium } from 'playwright';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const dist = path.join(root, 'dist');
const outDir = process.env.ARTIFACTS || '/opt/cursor/artifacts';
fs.mkdirSync(outDir, { recursive: true });

const server = http.createServer((req, res) => {
  const url = new URL(req.url || '/', 'http://localhost');
  let p = decodeURIComponent(url.pathname);
  if (p === '/') p = '/index.html';
  const file = path.join(dist, p.replace(/^\//, ''));
  if (!file.startsWith(dist) || !fs.existsSync(file) || !fs.statSync(file).isFile()) {
    res.writeHead(404);
    return res.end('missing');
  }
  const ext = path.extname(file);
  const types = {
    '.html': 'text/html; charset=utf-8',
    '.js': 'text/javascript; charset=utf-8',
    '.css': 'text/css; charset=utf-8',
    '.json': 'application/json',
    '.bin': 'application/octet-stream',
    '.svg': 'image/svg+xml',
  };
  const type = types[ext] || (ext === '.js' ? 'text/javascript' : 'application/octet-stream');
  res.writeHead(200, { 'Content-Type': type });
  res.end(fs.readFileSync(file));
});

await new Promise((r) => server.listen(0, '127.0.0.1', r));
const base = `http://127.0.0.1:${server.address().port}`;

const histF = [];
const now = Date.now();
for (let i = 0; i < 48; i++) {
  histF.push({ real: 68 + 2 * Math.sin(i / 6), ts: new Date(now - (48 - i) * 3600_000).toISOString() });
}

// A small Normal Framework: BOPTEST points, the boptest-twin hook, two relay outputs and the command service.
const iso = () => new Date().toISOString();
const bop = {
  bop_zone_temp_c: 21.2, bop_outdoor_temp_c: 0.8, bop_hp_power_w: 2470, bop_floor_heat_w: 2470, bop_setpoint_c: 21,
  bop_heat_setpoint_c: 21, bop_cdl_heating: 0, bop_next_heating: 0, bop_next_cooling: 0, bop_mode: 1,
  bop_sim_time_h: 120.5, bop_step_s: 900, bop_running: 1, bop_seq: 42,
};
let coolSp = 24;
const relays = [
  { name: 'MOCK RELAY 1', object: 'bo.1', about: 'Mock relay 1 command', slots: Array(16).fill(null) },
  { name: 'MOCK RELAY 2', object: 'bo.2', about: 'Mock relay 2 command', slots: Array(16).fill(null) },
];
const commands = new Map();
const runs = [];
const defaultPoints = () => [
  { name: 'STAT ZN-T', uuid: 'bench-uuid', units: 'DEG_F', latestValue: { real: 70.2, ts: iso() } },
  ...relays.map((r) => ({
    name: r.name, uuid: r.object, protocolId: r.object, attrs: { prop_description: r.about },
    hpldata: { deviceAddress: { mac: 'AAAA', net: 1, adr: 'AQ==', portId: 1 } },
  })),
];

function hook(args) {
  if (args.action === 'setpoint') {
    bop.bop_heat_setpoint_c = Number(args.heat_sp_c);
    coolSp = Number(args.cool_sp_c);
    bop.bop_next_heating = Number(bop.bop_heat_setpoint_c - bop.bop_zone_temp_c > 0.5);
    bop.bop_next_cooling = Number(bop.bop_zone_temp_c - coolSp > 0.5);
  }
  if (args.action === 'stop') bop.bop_running = 0;
  return { ok: true, cool_sp_c: coolSp, sample_id: bop.bop_seq, points: { ...bop } };
}

function nfAnswer(method, u, body) {
  const p = u.pathname;
  if (p.endsWith('/point/data')) return { data: [{ uuid: 'bench-uuid', values: histF }] };
  if (p.endsWith('/point/points')) {
    const automation = Object.entries(bop).map(([name, real]) => ({ name, uuid: `uuid-${name}`, latestValue: { real, ts: iso() } }));
    return { points: u.searchParams.get('layer') === 'automation' ? automation : defaultPoints() };
  }
  if (p.endsWith('/readproperty')) {
    const { slots } = relays.find((r) => r.object === `bo.${u.searchParams.get('object_id.instance')}`);
    if (u.searchParams.get('property_id') === 'PROP_PRIORITY_ARRAY') {
      return { value: { array: slots.map((v) => (v === null ? { null: true, array: [] } : { enumerated: v, array: [] })) } };
    }
    return { value: { enumerated: slots.find((v) => v !== null) ?? 0, array: [] } };
  }
  if (p.endsWith('/hooks/boptest-twin/runs')) return { runs };
  if (p.endsWith('/hooks/boptest-twin')) {
    const pid = String(runs.length + 1);
    runs.unshift({ pid, state: 'STATE_SUCCESS', args: body, results: { a: { returnValue: JSON.stringify(hook(body)) } } });
    return { pid };
  }
  if (method === 'POST' && p === '/api/v2/command') {
    const id = String(commands.size + 1);
    commands.set(id, []);
    return { id };
  }
  if (method === 'POST' && p === '/api/v2/command/write') {
    for (const w of body.writes) {
      const r = relays.find((x) => x.object === w.point.uuid);
      setTimeout(() => (r.slots[11] = w.value.real), 1500); // the device takes it after the answer
      commands.get(body.command_id).push(r);
    }
    return { writes: body.writes, errors: [] };
  }
  if (method === 'DELETE') commands.get(p.split('/').pop())?.forEach((r) => setTimeout(() => (r.slots[11] = null), 1500));
  return {};
}

function nfRoute(route) {
  const q = route.request();
  const answer = nfAnswer(q.method(), new URL(q.url()), q.postData() ? q.postDataJSON() : undefined);
  return route.fulfill({ contentType: 'application/json', body: JSON.stringify(answer) });
}

const browser = await chromium.launch({
  executablePath: process.env.CHROME_PATH || undefined,
  args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader'],
});
const page = await browser.newPage({ viewport: { width: 1280, height: 720 } });
const errors = [];
page.on('pageerror', (e) => errors.push(String(e)));
page.on('console', (msg) => {
  const t = msg.text();
  if (msg.type() === 'error' && !/Failed to load resource/i.test(t)) errors.push(t);
});

await page.addInitScript(() => {
  window.__TWIN_TEST__ = true;
  Crypto.prototype.randomUUID = undefined; // as on a plain-HTTP LAN address
  const setNf = () => document.querySelector('meta[name="twin-backend"]')?.setAttribute('content', 'nf');
  setNf();
  document.addEventListener('DOMContentLoaded', setNf);
});
await page.route('**/api/v*/**', nfRoute);

await page.goto(`${base}/index.html`, { waitUntil: 'networkidle' });
await page.waitForSelector('canvas', { timeout: 20000 });
await page.waitForFunction(() => document.body.innerText.includes('Heat SP'), { timeout: 20000 });
await page.waitForTimeout(4000);

const camBefore = await page.evaluate(() => window.__twinCam?.slice());
const canvas = page.locator('canvas');
const box = await canvas.boundingBox();
if (box) {
  await page.mouse.move(box.x + box.width * 0.5, box.y + box.height * 0.5);
  await page.mouse.down();
  await page.mouse.move(box.x + box.width * 0.65, box.y + box.height * 0.42, { steps: 12 });
  await page.mouse.up();
  await page.waitForTimeout(800);
}
const camAfter = await page.evaluate(() => window.__twinCam?.slice());
const orbitMoved =
  camBefore &&
  camAfter &&
  Math.hypot(camAfter[0] - camBefore[0], camAfter[1] - camBefore[1], camAfter[2] - camBefore[2]) > 0.15;
if (!orbitMoved) {
  errors.push('OrbitControls did not move the camera after drag');
}

await page.click('[data-testid="reset-view"]');
await page.waitForTimeout(2500);
const overviewText = await page.innerText('body');
if (!/Thermostat\s*21\.0°C/.test(overviewText)) errors.push('thermostat tag missing from the overview');
const overviewPath = path.join(outDir, 'twin_overview_c.png');
await page.screenshot({ path: overviewPath, fullPage: false });

const shots = [overviewPath];
const shot = async (name) => {
  const file = path.join(outDir, name);
  await page.screenshot({ path: file, fullPage: false });
  shots.push(file);
};
const check = (ok, text) => {
  if (!ok) errors.push(text);
};
async function settle() {
  let last;
  for (let i = 0; i < 60; i++) {
    await page.waitForTimeout(150);
    const cam = await page.evaluate(() => window.__twinCam?.slice());
    if (last && cam && Math.hypot(...cam.map((x, k) => x - last[k])) < 0.001) return;
    last = cam;
  }
}

// Thermostat on the inside wall, with the setpoint changed on its face.
await page.click('[data-testid="focus-thermostat"]');
await page.waitForFunction(() => window.__twinFocus === 'thermostat', { timeout: 10000 });
await settle();
await page.click('[data-testid="face-heat-sp-up"]');
await page.waitForFunction(() => document.querySelector('[data-testid="sp-state"]')?.textContent === 'active', { timeout: 15000 });
check(bop.bop_heat_setpoint_c === 21.5, `thermostat + did not reach the hook (${bop.bop_heat_setpoint_c})`);
const card = await page.locator('[data-testid="thermostat-card"]').boundingBox();
check(card && card.width > 300 && card.x > 0 && card.y > 44 && card.y + card.height < 696, `thermostat face is not fully in view: ${JSON.stringify(card)}`);
check(await page.evaluate(() => window.__twinFocus === 'thermostat'), 'using the thermostat buttons left the thermostat view');
await shot('twin_focus_thermostat.png');

// Imperial, from the overview.
await page.click('[data-testid="reset-view"]');
await page.click('button:has-text("SI °C")');
await settle();
const bodyF = await page.innerText('body');
check(/Zone Air\s*70\.2°F/.test(bodyF) && /Outdoor Air\s*33\.4°F/.test(bodyF), 'Imperial overview does not show °F callouts');
await shot('twin_overview_f.png');

// Bench point, chart and relays: nothing is written before Arm, a heating call energizes, Stop releases.
await page.goto(`${base}/index.html?bench=${encodeURIComponent('STAT ZN-T')}&heatRelay=bo.1&coolRelay=bo.2`, { waitUntil: 'load' });
await page.waitForFunction(
  () => document.body.innerText.includes('Mock relay 2') && document.body.innerText.includes('bench vs sim'),
  { timeout: 25000 },
);
await page.waitForTimeout(2500);
const benchBody = await page.innerText('body');
check(/STAT ZN-T[\s\S]{0,40}21\.\d°C/.test(benchBody), 'STAT ZN-T bench pill did not show converted Celsius near zone temp');
await page.fill('[data-testid="heat-sp"]', '23');
await page.press('[data-testid="heat-sp"]', 'Enter');
await page.waitForFunction(() => /CDL heating call: yes/.test(document.body.innerText), { timeout: 15000 });
await page.waitForTimeout(1500);
check(commands.size === 0, 'a relay was commanded while disarmed');
await page.click('[data-testid="relay-arm"]');
await page.waitForFunction(() => /ON/.test(document.querySelector('[data-testid="relay-heat"]')?.innerText || ''), { timeout: 15000 });
check(relays[0].slots[11] === 1 && relays[1].slots[11] === null, 'the heating call did not energize only relay 1');
await page.waitForTimeout(500);
await shot('twin_bench_relay_on.png');

await page.fill('[data-testid="cool-sp"]', '19');
await page.press('[data-testid="cool-sp"]', 'Enter');
await page.waitForFunction(() => /ON/.test(document.querySelector('[data-testid="relay-cool"]')?.innerText || ''), { timeout: 15000 });
check(relays[0].slots[11] === null, 'the heating relay stayed on during a cooling call');
await page.click('button:text-is("Stop")');
await page.waitForFunction(() => document.querySelector('[data-testid="relay-armed"]')?.textContent === 'DISARMED', { timeout: 15000 });
await page.waitForTimeout(500);
check(relays.every((r) => r.slots.every((v) => v === null)), 'Stop left a relay commanded');

await browser.close();
server.close();

const hashes = shots.map((p) => {
  const h = crypto.createHash('md5').update(fs.readFileSync(p)).digest('hex');
  return { p: path.basename(p), h };
});
const unique = new Set(hashes.map((x) => x.h));
if (unique.size !== hashes.length) {
  console.error('Screenshot hashes collide:', hashes);
  process.exit(1);
}

if (errors.length) {
  console.error('Failures:', errors);
  process.exit(1);
}
console.log('PASS: headless screenshots in', outDir);
console.log(hashes.map((x) => `${x.p} ${x.h}`).join('\n'));