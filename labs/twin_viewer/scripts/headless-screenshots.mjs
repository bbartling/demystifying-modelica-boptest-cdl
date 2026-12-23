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

const ts = new Date().toISOString();
const bop = (name, real) => ({ name, uuid: `uuid-${name}`, latestValue: { real, ts } });
const automationPoints = [
  bop('bop_zone_temp_c', 21.2),
  bop('bop_outdoor_temp_c', 0.8),
  bop('bop_hp_power_w', 2470),
  bop('bop_floor_heat_w', 2470),
  bop('bop_setpoint_c', 21),
  bop('bop_heat_setpoint_c', 21),
  bop('bop_cdl_heating', 1),
  bop('bop_sim_time_h', 120.5),
  bop('bop_step_s', 900),
  bop('bop_running', 1),
  bop('bop_seq', 42),
];
const benchPoint = {
  name: 'STAT ZN-T',
  uuid: 'bench-uuid',
  units: 'DEG_F',
  latestValue: { real: 70.2, ts },
};

function nfRoute(route) {
  const u = route.request().url();
  if (u.includes('/point/data')) {
    return route.fulfill({
      contentType: 'application/json',
      body: JSON.stringify({ data: [{ uuid: 'bench-uuid', values: histF }] }),
    });
  }
  if (u.includes('/point/points')) {
    const layer = new URL(u).searchParams.get('layer') || 'default';
    const points = layer === 'automation' ? automationPoints : [benchPoint];
    return route.fulfill({ contentType: 'application/json', body: JSON.stringify({ points }) });
  }
  return route.continue();
}

const browser = await chromium.launch({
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
  const setNf = () => document.querySelector('meta[name="twin-backend"]')?.setAttribute('content', 'nf');
  setNf();
  document.addEventListener('DOMContentLoaded', setNf);
});
await page.route('**/api/v1/point/**', nfRoute);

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

const overviewPath = path.join(outDir, 'twin_overview_c.png');
await page.screenshot({ path: overviewPath, fullPage: false });

await page.click('[data-testid="focus-thermostat"]');
await page.waitForFunction(() => window.__twinFocus === 'thermostat', { timeout: 10000 });
let camFocus;
for (let i = 0; i < 40; i++) {
  await page.waitForTimeout(100);
  const cam = await page.evaluate(() => window.__twinCam?.slice());
  if (camFocus && cam && Math.hypot(cam[0] - camFocus[0], cam[1] - camFocus[1], cam[2] - camFocus[2]) < 0.12) break;
  camFocus = cam;
}
await page.waitForTimeout(400);
const focusPath = path.join(outDir, 'twin_focus_thermostat.png');
await page.screenshot({ path: focusPath, fullPage: false });

const legendBtn = page.locator('button', { hasText: /SI °C|Imperial °F/ });
await legendBtn.click();
await page.waitForTimeout(1200);
const imperialPath = path.join(outDir, 'twin_imperial_legend.png');
await page.screenshot({ path: imperialPath, fullPage: false });
const bodyF = await page.innerText('body');
if (!bodyF.includes('°F')) errors.push('Imperial toggle did not show °F in the page');

await page.goto(`${base}/index.html?bench=${encodeURIComponent('STAT ZN-T')}`, { waitUntil: 'networkidle' });
await page.waitForFunction(
  () => document.body.innerText.includes('STAT ZN-T') && document.body.innerText.includes('bench vs sim'),
  { timeout: 25000 },
);
await page.waitForTimeout(2500);
const benchBody = await page.innerText('body');
if (/STAT ZN-T[\s\S]{0,24}70\.2°C/.test(benchBody)) {
  errors.push('STAT ZN-T bench pill was not converted from °F (shows 70.2°C)');
}
if (!/STAT ZN-T[\s\S]{0,40}21\.\d°C/.test(benchBody)) {
  errors.push('STAT ZN-T bench pill did not show converted Celsius near zone temp');
}
const benchPath = path.join(outDir, 'twin_bench_chart_mock.png');
await page.screenshot({ path: benchPath, fullPage: false });

await browser.close();
server.close();

const hashes = [overviewPath, focusPath, imperialPath, benchPath].map((p) => {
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