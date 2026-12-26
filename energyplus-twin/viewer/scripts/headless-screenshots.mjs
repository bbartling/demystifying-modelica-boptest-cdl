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
const run = { testid: 'mock', start: 120.5 * 3600, steps: 42, fan: 'auto', busy: false };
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
  if (args.action === 'stop') {
    bop.bop_running = 0;
    run.testid = null;
  }
  if (args.action === 'start') {
    if (run.busy) return { ok: false, error: 'the BOPTEST worker is busy with another test (still queued after 30 s); stop that test, then start again' };
    Object.assign(run, { testid: 'mock-2', start: 384 * 3600, steps: 0, fan: 'auto' });
    Object.assign(bop, { bop_running: 1, bop_zone_temp_c: 20.6, bop_sim_time_h: 384, bop_step_s: Number(args.step_s), bop_heat_setpoint_c: Number(args.heat_sp_c), bop_hp_power_w: 0 });
    coolSp = Number(args.cool_sp_c);
  }
  if (args.action === 'fan') run.fan = args.fan;
  if (args.action === 'step') {
    const n = Number(args.steps || 1);
    run.steps += n;
    bop.bop_sim_time_h += (n * bop.bop_step_s) / 3600;
    bop.bop_hp_power_w = bop.bop_next_heating ? 2470 : 0;
  }
  if (args.action !== 'status') bop.bop_seq += 1;
  const on = run.fan === 'on' || bop.bop_hp_power_w > 0;
  const fan = { supported: true, role: 'heat pump outdoor (evaporator) fan', command: run.fan, on, override_active: run.fan === 'on', power_w: on ? 510.2 : 0 };
  return {
    ok: true, testid: run.testid, cool_sp_c: coolSp, sample_id: bop.bop_seq, points: { ...bop }, fan,
    start_time_s: run.start, sim_time_s: bop.bop_sim_time_h * 3600, step_s: bop.bop_step_s, steps: run.steps,
  };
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
    const entry = { pid, state: 'STATE_RUNNING', args: body, results: {} };
    runs.unshift(entry);
    const wait = body.action === 'start' ? 3000 : 100;
    setTimeout(() => {
      const answer = hook(body);
      Object.assign(entry, { state: answer.ok ? 'STATE_SUCCESS' : 'STATE_ERROR', results: { a: { returnValue: JSON.stringify(answer) } } });
    }, wait);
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
await page.route('http://192.0.2.10:5000/**', (r) => r.fulfill({ status: 200, body: '{}' }));
const BOPTEST = 'boptest=http://192.0.2.10:5000';

await page.goto(`${base}/index.html?${BOPTEST}`, { waitUntil: 'networkidle' });
await page.waitForSelector('canvas', { timeout: 20000 });
await page.waitForFunction(() => document.body.innerText.includes('Zone setpoint'), { timeout: 20000 });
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
if (!/Thermostat\s*Zone SP\s*22\.5°C/.test(overviewText)) errors.push('thermostat tag missing from the overview');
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
await page.click('[data-testid="face-zone-sp-up"]');
await page.waitForFunction(() => document.querySelector('[data-testid="sp-state"]')?.dataset.applied === 'true', { timeout: 15000 });
check(bop.bop_heat_setpoint_c === 22 && coolSp === 24, `thermostat + did not reach the hook (${bop.bop_heat_setpoint_c})`);
const card = await page.locator('[data-testid="thermostat-card"]').boundingBox();
check(card && card.width > 300 && card.x > 0 && card.y > 80 && card.y + card.height < 696, `thermostat face is not fully in view: ${JSON.stringify(card)}`);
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
await page.goto(`${base}/index.html?${BOPTEST}&bench=${encodeURIComponent('STAT ZN-T')}&heatRelay=bo.1&coolRelay=bo.2`, { waitUntil: 'load' });
await page.waitForFunction(
  () => document.body.innerText.includes('Mock relay 2') && document.body.innerText.includes('bench vs sim'),
  { timeout: 25000 },
);
await page.waitForTimeout(2500);
const benchBody = await page.innerText('body');
check(/STAT ZN-T[\s\S]{0,40}21\.\d°C/.test(benchBody), 'STAT ZN-T bench pill did not show converted Celsius near zone temp');
await page.click('[data-testid="sp-mode"]'); // separate heat and cool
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

await page.click('[data-testid="sp-mode"]'); // back to one setpoint

// Start to finish with one setpoint: nothing moves before Start, and every state has a name.
const phase = (name) => page.waitForFunction((n) => document.querySelector('[data-testid="phase"]')?.dataset.phase === n, name, { timeout: 20000 });
const text = (id) => page.locator(`[data-testid="${id}"]`).innerText();
Object.assign(bop, { bop_running: 0, bop_next_heating: 0, bop_next_cooling: 0 });
await page.goto(`${base}/index.html?${BOPTEST}`, { waitUntil: 'networkidle' });
await phase('idle');
await page.waitForFunction(() => document.querySelector('[data-testid="reach"]')?.textContent === 'reachable', { timeout: 10000 });
check(/Press Start/.test(await text('message')), 'the idle state does not say what to do');
check(await page.locator('[data-testid="play"]').isDisabled(), 'Play is enabled before Start');
check((await page.locator('.twin-fan').count()) === 0, 'the fan turns before Start');
check((await page.locator('[data-on="true"]').count()) === 0, 'a coil glows before Start');
await page.waitForTimeout(1500);
await shot('twin_idle.png');

run.busy = true;
await page.click('[data-testid="start"]');
await phase('error');
check(/busy with another simulation/.test(await text('message')), `busy worker not explained: ${await text('message')}`);
await shot('twin_boptest_busy.png');
run.busy = false;

await page.fill('[data-testid="zone-sp"]', '20');
await page.press('[data-testid="zone-sp"]', 'Enter');
check(/Heat 19\.0°C \/ Cool 21\.0°C \(±1\.0 °C\)/.test(await text('sp-exact')), `deadband text: ${await text('sp-exact')}`);
await page.selectOption('[data-testid="duration"]', '1');
await page.click('[data-testid="start"]');
await phase('starting');
await page.waitForTimeout(1200);
check(Number.parseInt(await text('elapsed'), 10) >= 1, 'no elapsed time while starting');
await shot('twin_starting.png');
await phase('ready');
check(bop.bop_heat_setpoint_c === 19 && coolSp === 21 && bop.bop_step_s === 300, 'Start did not send 19 / 21 °C and the 5 min step');

await page.click('[data-testid="fan-on"]');
await page.waitForFunction(() => /next step/.test(document.querySelector('[data-testid="fan-state"]')?.textContent || ''), { timeout: 10000 });
check((await page.locator('.twin-fan').count()) === 1, 'the fan answer of BOPTEST is not shown');
await page.click('[data-testid="step"]');
await page.waitForFunction(() => /held on/.test(document.querySelector('[data-testid="fan-state"]')?.textContent || ''), { timeout: 10000 });
check(/ON · 510 W/.test(await text('fan-value')), `fan readback: ${await text('fan-value')}`);
await page.waitForTimeout(400);
await shot('twin_fan_on.png');
await page.click('[data-testid="fan-auto"]');
await page.waitForTimeout(1500);

await page.fill('[data-testid="zone-sp"]', '23');
await page.press('[data-testid="zone-sp"]', 'Enter');
await page.waitForFunction(() => document.querySelector('[data-testid="sp-state"]')?.dataset.applied === 'true', { timeout: 15000 });
await page.click('[data-testid="step"]');
await page.waitForFunction(() => document.querySelector('[data-testid="heat-coil"]')?.dataset.on === 'true', { timeout: 15000 });
check(/Heat SP\s*22\.0°C/.test(await text('tag-sp')), `heating call shows ${await text('tag-sp')}`);
await page.click('[data-testid="play"]');
await phase('running');
await page.waitForTimeout(2200);
await shot('twin_running_heating.png');
check((await page.locator('.twin-fan').count()) === 1, 'the fan does not follow the heat pump');
await phase('finished');
check(/^100%/.test(await text('progress')) && Math.abs(bop.bop_sim_time_h - 385) < 1e-6, `the 1 h run ended at ${await text('progress')}, ${bop.bop_sim_time_h}`);

await page.selectOption('[data-testid="duration"]', '24');
await page.fill('[data-testid="zone-sp"]', '18.5');
await page.press('[data-testid="zone-sp"]', 'Enter');
await page.waitForFunction(() => document.querySelector('[data-testid="cool-coil"]')?.dataset.on === 'true', { timeout: 15000 });
await page.click('[data-testid="step"]');
await page.waitForFunction(() => document.querySelector('[data-testid="heat-coil"]')?.dataset.on === 'false', { timeout: 15000 });
check(/Cool SP\s*19\.5°C/.test(await text('tag-sp')), `cooling call shows ${await text('tag-sp')}`);
await page.waitForFunction(() => document.querySelector('[data-testid="fan-wheel"]')?.dataset.turning === 'false', { timeout: 10000 });
await page.waitForTimeout(800);
await shot('twin_cooling_call.png');
await page.click('[data-testid="stop"]');
await phase('idle');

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