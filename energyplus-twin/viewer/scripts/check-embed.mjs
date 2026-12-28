// Builds the embed library, serves it with a test page on a free local port and drives it in the installed Edge.
// Every animation frame is compared with reference pictures, so that no value of another model can show, not even for a moment.
//   node scripts/check-embed.mjs [library entry]        BROWSER_CHANNEL=chrome for another installed browser
import { mkdtempSync, readFileSync, rmSync } from 'node:fs';
import { createServer } from 'node:http';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { chromium } from '@playwright/test';
import { build } from 'vite';

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, '..');
const entry = path.resolve(root, process.argv[2] ?? 'src/embed/house-viewer.ts');
const geometry = path.resolve(root, '../../demystifying-modelica-boptest-cdl/labs/tutorial05/webgl/StreamingAssets/geometry.json');
const out = mkdtempSync(path.join(tmpdir(), 'check-embed-'));

await build({
  root,
  configFile: path.join(root, 'vite.embed.config.ts'),
  logLevel: 'warn',
  publicDir: false,
  resolve: { dedupe: ['react', 'react-dom', 'three', '@react-three/fiber', '@react-three/drei'] },
  build: { outDir: out, emptyOutDir: true, lib: { entry, formats: ['es'], fileName: 'house-viewer', cssFileName: 'house-viewer' } },
});

const requests = {};
const held = [];
const files = {
  '/': [path.join(here, 'check-embed.html'), 'text/html'],
  '/house-viewer.js': [path.join(out, 'house-viewer.js'), 'text/javascript'],
  '/house-viewer.css': [path.join(out, 'house-viewer.css'), 'text/css'],
  '/streaming/geometry.json': [geometry, 'application/json'],
};
const server = createServer((req, res) => {
  const url = new URL(req.url, 'http://x').pathname;
  requests[url] = (requests[url] ?? 0) + 1;
  const send = ([file, type]) => { res.writeHead(200, { 'content-type': type, 'cache-control': 'no-store' }); res.end(readFileSync(file)); };
  if (url === '/slow/geometry.json') held.push(() => send(files['/streaming/geometry.json']));
  else if (files[url]) send(files[url]);
  else { res.writeHead(404); res.end(); }
});
await new Promise((r) => server.listen(0, '127.0.0.1', r));

const problems = [];
const expect = (ok, what) => { if (!ok) problems.push(what); };
const browser = await chromium.launch({ channel: process.env.BROWSER_CHANNEL || 'msedge', args: ['--use-angle=swiftshader', '--enable-unsafe-swiftshader'] });
try {
  const page = await browser.newPage({ viewport: { width: 700, height: 500 } });
  page.on('pageerror', (e) => problems.push(`page error: ${e.message}`));
  page.on('console', (m) => { if (m.type() === 'error' && !m.location().url.includes('/missing/')) problems.push(`console: ${m.text()}`); });
  // Without this a WebGL canvas can not be read back after it was shown.
  await page.addInitScript(() => {
    const get = HTMLCanvasElement.prototype.getContext;
    HTMLCanvasElement.prototype.getContext = function (type, options) {
      return get.call(this, type, String(type).startsWith('webgl') ? { ...options, preserveDrawingBuffer: true } : options);
    };
  });
  await page.goto(`http://127.0.0.1:${server.address().port}/`);
  await page.waitForFunction(() => window.check, null, { timeout: 15000 });

  const model = (version_id, revision, kind = 'bundled_house') => ({ version_id, revision, drawing: { kind } });
  const office = model('office', 9, null);
  const call = (method, ...args) => page.evaluate(([m, a]) => { window.check.from = window.check.log.length; window.check.viewer[m](...a); }, [method, args]);
  const readings = async (zoneC, of) => page.evaluate(([c, n]) => { window.check.from = window.check.log.length; window.check.viewer.setSignals(window.check.running(c), ...(n ? [n] : [])); }, [zoneC, of]);
  const settle = () => page.evaluate(() => window.check.frames(20));
  const open = async (options) => {
    await page.evaluate((o) => window.check.open(o), options);
    await page.waitForFunction(() => window.check.stage().querySelector('canvas')?.width > 300, null, { timeout: 30000 });
    await settle();
  };

  await open({ model: model('ref', 1) });
  await page.evaluate(() => window.check.keep('none'));
  for (const [name, c] of [['hot', 35], ['cold', -5], ['mild', 17]]) {
    await readings(c);
    await settle();
    await page.evaluate((n) => window.check.keep(n), name);
  }
  for (const [a, b] of [['none', 'hot'], ['none', 'cold'], ['none', 'mild'], ['hot', 'cold'], ['hot', 'mild']]) {
    const d = await page.evaluate(([x, y]) => window.check.difference(x, y), [a, b]);
    expect(d > 1, `the pictures "${a}" and "${b}" can not be told apart (${d.toFixed(2)})`);
  }

  const VALUES = ['hot', 'cold', 'mild'];
  let shown = 'none';
  let seen = 0;
  let worst = 0;
  // New readings of the same model may take a few frames until they are drawn. Readings of the model before may not stay for a single one.
  async function step(label, action, want, note = '') {
    const switched = String(action).includes("'setModel'");
    await action();
    await settle();
    const frames = await page.evaluate(() => window.check.log.slice(window.check.from));
    // Counted in animation frames: a change of the page between two of them does not redraw the picture.
    let lag = 0;
    for (let painted = 0; !switched && lag < frames.length && painted < 6 && frames[lag].kind === shown && shown !== want; lag++) painted += frames[lag].painted;
    worst = Math.max(worst, frames.slice(0, lag).filter((f) => f.painted).length);
    // After a switch the drawing starts empty, so pictures without values may come first.
    const wrong = switched ? frames.filter((f) => f.kind !== want && VALUES.includes(f.kind)) : frames.slice(lag).filter((f) => f.kind !== want);
    expect(frames.at(-1).kind === want, `${label}: it ends with "${frames.at(-1).kind}" instead of "${want}"`);
    expect(!wrong.length, `${label}: ${wrong.length} of ${frames.length} frames show "${[...new Set(wrong.map((f) => f.kind))].join(', ')}" instead of "${want}"`);
    const last = frames.at(-1);
    expect(note ? last.note.includes(note) : last.note === '', `${label}: the note reads "${last.note}", expected ${note ? `"${note}"` : 'none'}`);
    seen += frames.length;
    shown = want;
  }

  await open({});
  await step('no model, readings', () => readings(35), 'none', 'no values are shown');
  await step('another building', () => call('setModel', office), 'none', 'another building');
  await step('readings of that building', () => readings(35), 'none', 'another building');
  await step('model unknown', () => call('setModel', null), 'none', 'no values are shown');
  await step('the house after that', () => call('setModel', model('h1', 1)), 'none');
  await step('readings of the house', () => readings(35, { version_id: 'h1', revision: 1 }), 'hot');
  await step('same model again', () => call('setModel', model('h1', 1)), 'hot');
  await step('next publication', () => call('setModel', model('h2', 2)), 'none');
  await step('late readings of the old model', () => readings(35, { version_id: 'h1', revision: 1 }), 'none');
  await step('readings before their model', () => readings(-5, { version_id: 'h3', revision: 3 }), 'none');
  await step('that model arrives', () => call('setModel', model('h3', 3)), 'cold');
  await step('its live readings', () => readings(17), 'mild');
  await step('model unknown again', () => call('setModel', null), 'none', 'no values are shown');
  await step('another house model', () => call('setModel', model('h4', 4)), 'none');
  for (let i = 0; i < 20; i++) await readings(35);
  await settle();
  expect(await page.evaluate(() => window.check.ready) === 1, `onReady was called ${await page.evaluate(() => window.check.ready)} times`);
  expect(await page.evaluate(() => !!window.check.viewer.geometry), 'geometry is not available after loading');

  const before = requests['/streaming/geometry.json'];
  await open({ geometryUrl: 'streaming/' });
  shown = 'none';
  await step('own drawing, readings', () => readings(35), 'hot');
  await step('own drawing, model named', () => call('setModel', office), 'none');
  await step('own drawing, readings of it', () => readings(-5), 'cold');
  await step('own drawing, model gone', () => call('setModel', null), 'none');
  // One for each mount, two where React runs effects twice; never one for each update.
  expect(requests['/streaming/geometry.json'] - before <= 2, `the drawing was fetched ${requests['/streaming/geometry.json'] - before} times for one viewer`);

  await page.evaluate(() => window.check.open({ geometryUrl: 'missing/' }));
  await page.waitForFunction(() => window.check.stage().querySelector('[role="alert"]'), null, { timeout: 5000 }).catch(() => problems.push('a failed load of the drawing shows no message'));
  expect(await page.evaluate(() => window.check.ready) === 0, 'onReady was called although the drawing did not load');

  await page.evaluate(() => window.check.open({ geometryUrl: 'slow/' }));
  await page.waitForTimeout(300);
  const gone = await page.evaluate(() => { const viewer = window.check.viewer; window.check.viewer.destroy(); window.check.gone = viewer; return window.check.stage().childElementCount; });
  held.splice(0).forEach((release) => release());
  await page.waitForTimeout(300);
  const after = await page.evaluate(() => ({ children: window.check.stage().childElementCount, ready: window.check.ready, geometry: !!window.check.gone.geometry }));
  expect(gone === 0 && after.children === 0, 'destroy left something on the page');
  expect(after.ready === 0 && !after.geometry, 'a drawing that arrived after destroy was still set');
  console.log(`${seen} records checked during the switches; new readings of the same model were drawn after at most ${worst} animation frames`);
} catch (e) {
  problems.push(`the check stopped: ${e.message.split('\n')[0]}`);
} finally {
  await browser.close();
  server.closeAllConnections();
  server.close();
  rmSync(out, { recursive: true, force: true });
}
if (problems.length) {
  console.error(problems.join('\n'));
  process.exit(1);
}
console.log('embed check passed');
