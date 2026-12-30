// The side by side page in a real browser, against a TEST server that has forecasts of made recordings (examples/buildings/record.py and
// examples/forecast/synthetic.py) and one plain run.
//   node scripts/check-compare.mjs <test server> <folder for pictures>
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { chromium } from '@playwright/test';

const [base, shots] = process.argv.slice(2);
if (!shots) throw new Error('usage: check-compare.mjs <test server> <folder for pictures>');
mkdirSync(shots, { recursive: true });
const browser = await chromium.launch({ channel: process.env.BROWSER_CHANNEL || undefined, args: process.env.BROWSER_GPU ? [] : ['--use-angle=swiftshader', '--enable-unsafe-swiftshader'] });
const problems = [];
let checks = 0, cut = false; // cut: without a server on purpose
const ok = (is, text) => { checks++; if (!is) { problems.push(text); console.log('PROBLEM', text); } };
const context = await browser.newContext({ viewport: { width: 1440, height: 1000 }, acceptDownloads: true });
const page = await context.newPage();
page.setDefaultTimeout(20000);
page.on('pageerror', (e) => ok(false, `exception: ${e.message}`));
page.on('console', (m) => { if (m.type() === 'error' && !cut) ok(false, `console: ${m.text()}`); });
page.on('response', (r) => { if (r.status() >= 400) console.log(r.status(), r.url()); });
const id = (name) => page.getByTestId(name);
const sign = (v, unit) => { const t = v.toFixed(2); return `${Number(t) === 0 ? '0.00' : v > 0 ? `+${t}` : t} ${unit}`; };
const get = async (p) => (await fetch(base + p)).json();
const shot = async (name) => {
  for (const [size, w, h] of [['desktop', 1440, 1000], ['phone', 390, 844]]) {
    await page.setViewportSize({ width: w, height: h });
    await page.waitForTimeout(500);
    const wide = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
    ok(wide <= 0, `${name} ${size}: the page is ${wide} px too wide`);
    await page.locator('.cmp').evaluate((e) => { e.scrollTop = 0; });
    await page.screenshot({ path: path.join(shots, `${name}-${size}.png`) });
    await page.locator('.cmp').evaluate((e) => { e.scrollTop = e.scrollHeight; });
    await page.screenshot({ path: path.join(shots, `${name}-${size}-end.png`) });
    await page.locator('.cmp').evaluate((e) => { e.scrollTop = 0; });
  }
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.waitForTimeout(300);
};
const minute = (n) => id('cmp-minute').evaluate((e, v) => { Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(e, v); e.dispatchEvent(new Event('input', { bubbles: true })); }, String(n));
/** The colour counts of one quarter of the picture. */
const quarter = async (i) => {
  const box = await page.locator('.cmp-canvas').boundingBox();
  const png = await page.screenshot({ clip: { x: box.x + (i % 2) * box.width / 2, y: box.y + (i > 1 ? box.height / 2 : 0) + 50, width: box.width / 2, height: box.height / 2 - 50 } });
  return png.toString('base64');
};

const all = (await get('/api/forecasts')).forecasts.filter((f) => f.state === 'done');
const many = all.find((f) => f.targets.length > 10), two = all.find((f) => f.targets.length <= 14 && f.targets.includes('ZA-T'));
const doc = await get(`/api/forecasts/${many.forecast_id}/zones?limit=1440`);

// 1. Four views of one building, one camera, one clock.
const began = Date.now();
await page.goto(`${base}/viewer/`);
await id('tab-compare').click();
await id('cmp-source').selectOption(`replay:${many.forecast_id}`);
await page.locator('.cmp-canvas canvas').waitFor();
await id('cmp-table').waitFor();
console.log(`first picture after ${Date.now() - began} ms`);
ok(await page.locator('.cmp-canvas canvas').count() === 1, 'the four views are not one picture');
const half = Math.floor(doc.minutes.length / 2);
await minute(half);
await page.waitForTimeout(600);
ok((await id('cmp-mode').innerText()).includes('Replay'), 'it does not say that this is a replay');
ok((await id('cmp-mode').innerText()).includes('synthetic'), 'it does not say that the sensors are synthetic');
ok((await id('cmp-clock').innerText()).includes(doc.minutes[half].local.slice(11, 16)), 'the clock shows another minute');
const pictures = await Promise.all([0, 1, 2, 3].map(quarter));
ok(new Set(pictures).size === 4, 'two of the four views look the same');
const states = await page.locator('.cmp-states li').allInnerTexts();
for (const s of ['Old reading', 'Filled in', 'Refused by the source', 'Out of range', 'No sensor assigned']) ok(states.includes(s), `no mark for: ${s} (${states})`);
await shot('office');

// 2. The table has the numbers of the server, and a difference only where one exists.
for (const [n, z] of doc.zones.entries()) {
  const cells = await id('cmp-table').locator('tbody tr').nth(n).locator('td').allInnerTexts();
  const d = z.residual[half];
  ok(cells[5] === (d == null ? '—' : sign(d, 'K')), `${z.name}: difference ${cells[5]}, not ${d}`);
}

// 3. Turning one view turns all; a click picks a zone everywhere.
const box = await page.locator('.cmp-canvas').boundingBox();
await page.mouse.move(box.x + box.width / 4, box.y + box.height / 4);
await page.mouse.down();
await page.mouse.move(box.x + box.width / 4 + 140, box.y + box.height / 4 + 10, { steps: 8 });
await page.mouse.up();
await page.waitForTimeout(500);
const turned = await Promise.all([0, 1, 2, 3].map(quarter));
turned.forEach((p, i) => ok(p !== pictures[i], `view ${i + 1} did not turn with the others`));
const before = await id('cmp-measured').innerText();
let after = before;
for (const [fx, fy] of [[0.72, 0.75], [0.8, 0.8], [0.66, 0.7], [0.75, 0.68], [0.7, 0.82]]) {
  await page.mouse.click(box.x + box.width * fx, box.y + box.height * fy);
  await page.waitForTimeout(250);
  after = await id('cmp-measured').innerText();
  if (after !== before) break;
}
ok(after !== before, 'a click in the fourth view picked no other zone');

// 4. The marks follow the unit, and a difference has no offset.
await id('cmp-table').locator('.cmp-zone').first().click();
await minute(5);
const z0 = doc.zones[0];
await page.getByTestId('unit-F').first().click();
let cells = await id('cmp-table').locator('tbody tr').first().locator('td').allInnerTexts();
ok(cells[1] === `${(z0.measured[5] * 1.8 + 32).toFixed(1)} °F`, `measured ${cells[1]}`);
ok(cells[5] === sign(z0.residual[5] * 1.8, '°F'), `difference ${cells[5]}`);
await page.getByTestId('unit-C').first().click();

// 5. The trend moves the clock, and time runs.
const plot = await id('cmp-trend').locator('svg').boundingBox();
await id('cmp-trend').locator('svg').click({ position: { x: plot.width * 0.8, y: 60 } });
const at = Number(await id('cmp-minute').inputValue());
ok(at > doc.minutes.length * 0.7 && at < doc.minutes.length * 0.9, `a click at 80 % of the trend gave minute ${at}`);
await minute(0);
const frames = await page.evaluate(async () => {
  document.querySelector('[data-testid="cmp-play"]').click();
  const t = [];
  await new Promise((done) => { const f = (now) => { t.push(now); if (now - t[0] < 3000) requestAnimationFrame(f); else done(); }; requestAnimationFrame(f); });
  return t.slice(1).map((v, i) => v - t[i]).sort((a, b) => a - b);
});
console.log(`while time runs: ${frames.length} frames in 3 s, median ${frames[frames.length >> 1].toFixed(1)} ms, p95 ${frames[Math.floor(frames.length * 0.95)].toFixed(1)} ms`);
ok(Number(await id('cmp-minute').inputValue()) > 5, 'time does not run');
await id('cmp-play').click();

// 6. The small building: commands apart from equipment, and scores by mode.
await id('cmp-source').selectOption(`replay:${two.forecast_id}`);
await id('cmp-equipment').waitFor();
await id('cmp-table').locator('.cmp-zone', { hasText: 'Zone B' }).click();
await page.waitForTimeout(700);
const parts = await id('cmp-equipment').innerText();
ok(parts.includes('asked for') && parts.includes('ZB-DAMPER'), 'commands and equipment are not shown apart');
ok(await id('cmp-part').locator('option').count() > 2, 'there are no scores by mode');
await shot('two-zone');

// 7. A plain run has no sensor and says so.
const run = await page.locator('[data-testid="cmp-source"] optgroup[label="Simulation only"] option').first().getAttribute('value');
await id('cmp-source').selectOption(run);
await page.waitForTimeout(1500);
ok((await id('cmp-mode').innerText()).includes('Simulation only'), 'a plain run is not named as one');
await shot('simulation');

// The engineering report: what to leave alone, what to ask, and the file for an AI.
await id('tab-heat').click();
await id('engineering-report').waitFor({ timeout: 60000 });
ok(await id('eng-leave').locator('.eng-step').count() >= 8, 'the report does not say what to leave alone');
await id('eng-ask').locator('.eng-step').first().locator('summary').click();
ok((await id('eng-ask').locator('.eng-step').first().innerText()).includes('Leave it when'), 'a step has no reason to leave it');
const [report] = await Promise.all([page.waitForEvent('download'), id('eng-save').click()]);
await report.saveAs(path.join(shots, 'engineering.json'));
ok(JSON.parse(readFileSync(path.join(shots, 'engineering.json'), 'utf8')).format === 'twin-engineering-report/v1', 'the file for an AI has another form');
await id('engineering-report').scrollIntoViewIfNeeded();
for (const [size, w, h] of [['desktop', 1440, 1000], ['phone', 390, 844]]) {
  await page.setViewportSize({ width: w, height: h });
  await page.waitForTimeout(400);
  ok(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth) <= 0, `report ${size}: too wide`);
  await id('engineering-report').screenshot({ path: path.join(shots, `report-${size}.png`) });
}
await page.setViewportSize({ width: 1440, height: 1000 });
await id('eng-steps').click();
await id('eng-timesteps').waitFor({ timeout: 420000 });
ok(/With the same equipment/.test(await id('eng-timesteps').innerText()) && /Not tested/.test(await id('eng-timesteps').innerText()), 'the comparison of time steps does not say what it held and what it did not test');
await id('eng-timesteps').locator('summary').click();
ok(await id('eng-timesteps').locator('tbody tr').count() >= 8, 'the numbers of the comparison are missing');
await id('eng-timesteps').screenshot({ path: path.join(shots, 'timesteps.png') });
ok(await id('engineering-report').isVisible() && /ask first/.test(await id('engineering-report').innerText()), 'the report is gone after the comparison');
await id('tab-compare').click();
await id('cmp-source').waitFor();

// 8. Saved, then opened without a server.
await id('cmp-source').selectOption(`replay:${many.forecast_id}`);
await page.waitForTimeout(1500);
const [down] = await Promise.all([page.waitForEvent('download'), id('cmp-save').click()]);
const file = path.join(shots, 'saved.json');
await down.saveAs(file);
console.log(`saved file: ${(readFileSync(file).length / 1e6).toFixed(2)} MB`);
let asked = 0;
cut = true;
await context.route('**/api/**', (r) => { if (!r.request().url().includes('/api/model/identity')) asked++; return r.abort(); } /* the frame of the page asks for the identity by itself */);
await id('cmp-file').setInputFiles(file);
await page.waitForTimeout(1500);
ok((await id('cmp-mode').innerText()).includes('Saved file, read only'), 'a saved file is not named as one');
ok(await page.locator('.cmp-canvas canvas').count() === 1, 'a saved file is not drawn');
await minute(half);
const without = asked;
await id('cmp-table').locator('.cmp-zone').nth(3).click();
await page.waitForTimeout(500);
ok(asked === without, 'a saved file asked the server for more');
ok(await id('cmp-equipment').count() === 0, 'a saved file shows parts that it does not have');
await shot('saved');
writeFileSync(path.join(shots, 'broken.json'), JSON.stringify({ format: 'twin-comparison-file/v1' }));
await id('cmp-file').setInputFiles(path.join(shots, 'broken.json'));
await page.getByText('no comparison that was saved here').waitFor();

await browser.close();
console.log(problems.length ? `FAIL: ${problems.length} of ${checks} checks` : `PASS: ${checks} checks`);
process.exit(problems.length ? 1 : 0);
