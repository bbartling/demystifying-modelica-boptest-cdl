#!/usr/bin/env node
/** Headless WebGL screenshots (SwiftShader) for CI / cloud agents. */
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
  const types = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.json': 'application/json', '.bin': 'application/octet-stream' };
  res.writeHead(200, { 'Content-Type': types[ext] || 'application/octet-stream' });
  res.end(fs.readFileSync(file));
});

await new Promise((r) => server.listen(0, '127.0.0.1', r));
const base = `http://127.0.0.1:${server.address().port}`;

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

await page.goto(`${base}/index.html`, { waitUntil: 'networkidle' });
await page.waitForTimeout(2000);
await page.screenshot({ path: path.join(outDir, 'twin_overview_c.png'), fullPage: false });

await page.click('button[title="Reset view"]', { timeout: 5000 }).catch(() => {});
await page.evaluate(() => {
  const canvas = document.querySelector('canvas');
  canvas?.dispatchEvent(new MouseEvent('click', { bubbles: true, clientX: 640, clientY: 400 }));
});
await page.waitForTimeout(1500);
await page.screenshot({ path: path.join(outDir, 'twin_focus_thermostat.png') });

await page.emulateMedia({ prefersColorScheme: 'dark' });
await page.evaluate(() => {
  const btns = [...document.querySelectorAll('button')];
  const toggle = btns.find((b) => /°C|°F/.test(b.textContent || ''));
  toggle?.click();
});
await page.waitForTimeout(500);
await page.screenshot({ path: path.join(outDir, 'twin_imperial_legend.png') });

const hist = [];
const now = Date.now();
for (let i = 0; i < 48; i++) {
  hist.push({ real: 20.5 + 0.4 * Math.sin(i / 6), ts: new Date(now - (48 - i) * 3600_000).toISOString() });
}
await page.route('**/api/v1/point/**', async (route) => {
  const u = route.request().url();
  if (u.includes('/point/data')) {
    return route.fulfill({
      contentType: 'application/json',
      body: JSON.stringify({ data: [{ uuid: 'bench-uuid', values: hist }] }),
    });
  }
  if (u.includes('/point/points')) {
    return route.fulfill({
      contentType: 'application/json',
      body: JSON.stringify({
        points: [
          {
            name: 'STAT ZN-T',
            uuid: 'bench-uuid',
            units: 'DEG_C',
            latestValue: { real: 21.1, ts: new Date().toISOString() },
          },
          { name: 'bop_zone_temp_c', uuid: 'uuid-bop_zone_temp_c', latestValue: { real: 21.0, ts: new Date().toISOString() } },
          { name: 'bop_outdoor_temp_c', uuid: 'uuid-bop_outdoor_temp_c', latestValue: { real: 0.5, ts: new Date().toISOString() } },
          { name: 'bop_seq', uuid: 'uuid-bop_seq', latestValue: { real: 3, ts: new Date().toISOString() } },
          { name: 'bop_running', uuid: 'uuid-bop_running', latestValue: { real: 1, ts: new Date().toISOString() } },
          { name: 'bop_sim_time_h', uuid: 'uuid-bop_sim_time_h', latestValue: { real: 120.5, ts: new Date().toISOString() } },
          { name: 'bop_step_s', uuid: 'uuid-bop_step_s', latestValue: { real: 900, ts: new Date().toISOString() } },
        ],
      }),
    });
  }
  return route.continue();
});
await page.goto(`${base}/index.html?bench=STAT%20ZN-T`, { waitUntil: 'networkidle' });
await page.evaluate(() => document.querySelector('meta[name="twin-backend"]')?.setAttribute('content', 'nf'));
await page.waitForTimeout(2500);
await page.screenshot({ path: path.join(outDir, 'twin_bench_chart_mock.png') });

await browser.close();
server.close();

if (errors.length) {
  console.error('Console errors:', errors);
  process.exit(1);
}
console.log('PASS: headless screenshots in', outDir);