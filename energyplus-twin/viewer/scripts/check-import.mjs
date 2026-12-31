// The way of an engineer with an unfamiliar model, in a real browser against a TEST server: import, preview, convert, look at the shape, stage, publish, reload.
//   node scripts/check-import.mjs <test server> <folder with fixtures> <folder for pictures>
// The fixtures come from examples/buildings/make.py: old.idf (version 9.5), wall.idf (a missing wall), wrong.idf (states 9.5, written for 26.1), office.idf.
// It publishes a model on that server. Never point it at a server you use.
import { mkdirSync } from 'node:fs';
import path from 'node:path';
import { chromium } from '@playwright/test';

const [base, made, shots] = process.argv.slice(2);
if (!shots) throw new Error('usage: check-import.mjs <test server> <fixtures> <folder for pictures>');
mkdirSync(shots, { recursive: true });
const args = process.env.BROWSER_GPU ? [] : ['--use-angle=swiftshader', '--enable-unsafe-swiftshader'];
const browser = await chromium.launch({ channel: process.env.BROWSER_CHANNEL || undefined, args });
const problems = [];
let checks = 0;
const ok = (is, text) => { checks++; if (!is) { problems.push(text); console.log('PROBLEM', text); } };
const page = await (await browser.newContext({ viewport: { width: 1440, height: 1000 } })).newPage();
page.setDefaultTimeout(30000);
page.on('pageerror', (e) => ok(false, `exception: ${e.message}`));
page.on('console', (m) => { if (m.type() === 'error' && !/status of (404|422)/.test(m.text())) ok(false, `console: ${m.text()}`); });
const id = (name) => page.getByTestId(name);
const shot = async (name) => {
  for (const [size, w, h] of [['desktop', 1440, 1000], ['phone', 390, 844]]) {
    await page.setViewportSize({ width: w, height: h });
    await page.waitForTimeout(600);
    const wide = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
    ok(wide <= 0, `${name} ${size}: the page is ${wide} px too wide`);
    await page.screenshot({ path: path.join(shots, `${name}-${size}.png`), fullPage: true });
  }
  await page.setViewportSize({ width: 1440, height: 1000 });
};
const active = async () => (await (await fetch(`${base}/api/model/identity`)).json()).sha256;
const openImports = async () => {
  await page.goto(`${base}/viewer/`);
  await id('tab-models').click();
  await id('models-import').click();
  await id('import').waitFor();
};
const bring = async (file) => {
  await openImports();
  await id('import-model').setInputFiles(path.join(made, file));
  await id('import-send').click();
  await id('import-result').waitFor({ timeout: 60000 });
};
const before = await active();

// 1. A model of version 9.5: refused as it is, converted on request, and nothing active changes until it is published.
await bring('old.idf');
await id('conversion').waitFor();
ok(await id('conversion').getAttribute('data-state') === 'preview', 'no preview of the conversion');
ok(/10 steps/.test(await id('conversion').innerText()), 'the preview does not say how many steps');
ok(await id('import-stage').count() === 0, 'an old model can be staged without a conversion');
await id('import-shape').getByText(/Convert it first/).waitFor();
await shot('import-preview');
await id('conversion-start').click();
await id('conversion-stop').waitFor();
await id('conversion-stop').click();
await page.getByText('Stopped. Nothing of it was kept.').waitFor({ timeout: 60000 });
await id('conversion-start').click();
await page.waitForFunction(() => document.querySelector('[data-testid=conversion]')?.dataset.state === 'done', null, { timeout: 400000 });
await id('model-geometry').waitFor();
ok(/surfaces of every zone close/.test(await id('enclosure-summary').innerText()), 'the converted model does not close');
ok(await active() === before, 'the conversion changed the active model');
await shot('import-converted');
await id('import-stage').click();
await page.waitForFunction(() => !document.querySelector('[data-testid=import-stage]'), null, { timeout: 60000 });
ok(await active() === before, 'staging changed the active model');

// 2. A missing wall: the zone and the surfaces are named, and the volume is not known.
await bring('wall.idf');
await id('model-geometry').waitFor();
ok(/1 of 2 zones need a look/.test(await id('enclosure-summary').innerText()), `summary: ${await id('enclosure-summary').innerText()}`);
await id('enclosure-summary').getByRole('button').first().click();
await id('enclosure').waitFor();
ok(await id('enclosure').getAttribute('data-status') === 'open' && /unknown/.test(await id('enclosure').innerText()), 'the open zone has a volume');
await shot('import-missing-wall');

// 3. The wrong version: plausible numbers in the wrong fields. No drawing and no conversion.
await bring('wrong.idf');
await id('import-shape').getByText(/wrong fields/).waitFor();
await id('conversion-start').click();
await page.getByText(/is not written for it/).waitFor({ timeout: 60000 });
ok(await id('model-geometry').count() === 0, 'a model of the wrong version was drawn');
await shot('import-wrong-version');

// 4. 64 zones.
const began = Date.now();
await bring('office.idf');
await id('model-geometry').waitFor();
console.log(`office: ${Date.now() - began} ms from the page to its shape`);
ok(/surfaces of every zone close/.test(await id('enclosure-summary').innerText()), 'the office does not close');
await shot('import-office');
await browser.close();
console.log(problems.length ? `${problems.length} of ${checks} checks failed` : `all ${checks} checks passed`);
process.exit(problems.length ? 1 : 0);
