// The repetition of a calibrated year, the room of live predictions and the limit of points in a real browser, against a TEST server of its own.
// The server has a small calibrated import published, checked with made-up bills, and live predictions switched on and paused by a tiny budget.
//   node scripts/check-repeat.mjs <test server> <folder for pictures>
import { mkdirSync } from 'node:fs';
import path from 'node:path';
import { chromium } from '@playwright/test';

const [base, shots] = process.argv.slice(2);
if (!shots) throw new Error('usage: check-repeat.mjs <test server> <folder for pictures>');
mkdirSync(shots, { recursive: true });
const args = process.env.BROWSER_GPU ? [] : ['--use-angle=swiftshader', '--enable-unsafe-swiftshader'];
const browser = await chromium.launch({ channel: process.env.BROWSER_CHANNEL || undefined, args });
const problems = [];
let checks = 0;
const ok = (is, text) => { checks++; if (!is) { problems.push(text); console.log('PROBLEM', text); } };
const page = await (await browser.newContext({ viewport: { width: 1440, height: 1000 } })).newPage();
page.setDefaultTimeout(30000);
page.on('pageerror', (e) => ok(false, `exception: ${e.message}`));
page.on('console', (m) => { if (m.type() === 'error') ok(false, `console: ${m.text()}`); });
const id = (name) => page.getByTestId(name);
const get = async (p) => (await fetch(base + p)).json();
const shot = async (name) => {
  for (const [size, w, h] of [['desktop', 1440, 1000], ['phone', 390, 844]]) {
    await page.setViewportSize({ width: w, height: h });
    await page.waitForTimeout(300);
    const wide = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
    ok(wide <= 0, `${name} ${size}: the page is ${wide} px too wide`);
    await page.screenshot({ path: path.join(shots, `${name}-${size}.png`), fullPage: true });
  }
  await page.setViewportSize({ width: 1440, height: 1000 });
};
const repeats = async () => (await get('/api/calibration/repeats')).repeats;

const key = (await get('/api/calibration/start')).facts.imports.filter((i) => i.kind === 'calibrated').pop().import_id;
const stored = JSON.stringify((await get(`/api/model/imports/${key}`)).calibration);
await page.goto(`${base}/viewer/`);
await id('tab-gl14').click();
await id('repeat-look').click();
const plan = await id('repeat-preview').innerText();
for (const text of ['EnergyPlus 26.1', 'as at the check', 'Calendar', 'Schedules', 'not known', 'The stored score stays', '12 months of electricity']) ok(plan.includes(text), `the preview lacks "${text}"`);
ok((await repeats()).length === 0, 'looking started something');
await shot('preview');
await id('repeat-start').dblclick();
await id('repeat-progress').waitFor();
ok(await id('repeat-look').isDisabled(), 'a second one can be started while one runs');
await id('repeat-progress').getByRole('button', { name: 'Cancel' }).click();
await id('repeat-list').getByText('Cancelled. There is no result.').waitFor();
ok((await repeats()).length === 1, 'a double click started two');
await id('repeat-look').click();
await id('repeat-start').click();
await id('repeat-list').getByText('Every month is the same as in the stored check.').waitFor({ timeout: 180000 });
ok((await id('repeat-list').innerText()).includes('no check with bills that a fit did not see'), 'a repetition is not told apart from a holdout');
ok(JSON.stringify((await get(`/api/model/imports/${key}`)).calibration) === stored, 'the stored check changed');
await id('repeat-list').getByText('Months, kWh').first().click();
await shot('repeated');

await id('tab-compare').click();
await id('live-room').waitFor();
ok(await id('live-room').getAttribute('data-level') === 'paused', 'the pause is not shown');
ok((await id('live-room').innerText()).includes('Nothing is deleted by itself'), 'the pause does not say that nothing is deleted');
ok((await id('cmp-mode').innerText()).startsWith('Paused'), 'the page says live while it is paused');
await shot('paused');

await id('tab-models').click();
await id('models-equipment').click();
ok((await id('point-cost').innerText()).includes('of at most 2000 points'), 'the limit of points is not shown');
await browser.close();
console.log(problems.length ? `FAIL: ${problems.length} of ${checks} checks` : `PASS: ${checks} checks, pictures in ${shots}`);
process.exit(problems.length ? 1 : 0);
