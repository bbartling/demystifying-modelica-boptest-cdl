// Two whole ways through the product in a real browser, against an empty TEST server that nothing else uses.
//   node scripts/check-journey.mjs <test server> <folder with fixtures> <folder for pictures>
// fresh.idf (examples/buildings/make.py office), fresh.epw, fresh.jsonl (record.py), calibrated.idf, calibrated.epw and bills.json
// ({"monthly_kwh": [12 numbers]}). All of it is made up. The script publishes models on that server.
import { mkdirSync, readFileSync } from 'node:fs';
import path from 'node:path';
import { chromium } from '@playwright/test';

const [base, made, shots] = process.argv.slice(2);
if (!shots) throw new Error('usage: check-journey.mjs <test server> <fixtures> <folder for pictures>');
mkdirSync(shots, { recursive: true });
const browser = await chromium.launch({ channel: process.env.BROWSER_CHANNEL || undefined, args: process.env.BROWSER_GPU ? [] : ['--use-angle=swiftshader', '--enable-unsafe-swiftshader'] });
const problems = [], outside = new Set();
let checks = 0;
const ok = (is, text) => { checks++; if (!is) { problems.push(text); console.log('PROBLEM', text); } };
const page = await (await browser.newContext({ viewport: { width: 1440, height: 1000 } })).newPage();
page.setDefaultTimeout(30000);
page.on('pageerror', (e) => ok(false, `exception: ${e.message}`));
page.on('console', (m) => { if (m.type() === 'error') ok(false, `console: ${m.text()}`); });
page.on('request', (r) => { const u = new URL(r.url()); if (u.protocol.startsWith('http') && u.origin !== new URL(base).origin) outside.add(u.origin); });
const id = (name) => page.getByTestId(name);
const file = (name) => path.join(made, name);
const get = async (p, body) => { const r = await fetch(base + p, body && { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }); if (!r.ok) throw new Error(`${p}: ${r.status} ${await r.text()}`); return r.json(); };
let n = 0;
const shot = async (name) => { await page.waitForTimeout(500); await page.screenshot({ path: path.join(shots, `${String(++n).padStart(2, '0')}-${name}.png`) }); };
const models = async (pane) => { await page.goto(`${base}/viewer/`); await id('tab-models').click(); await id(`models-${pane}`).click(); };
const publish = async () => {
  await id('candidate-check').click();
  await id('candidate-result').waitFor({ timeout: 300000 });
  await id('candidate-publish').click();
  await id('candidate-confirm').click();
  await page.getByText('Published. It is the active model now.').waitFor({ timeout: 60000 });
};

// The first way: a building nobody here has seen, with its own weather.
const start = await get('/api/model/identity');
await models('import');
await id('import-model').setInputFiles(file('fresh.idf'));
await id('import-weather').setInputFiles(file('fresh.epw'));
await id('import-send').click();
await id('import-result').waitFor({ timeout: 60000 });
ok(/fresh\.epw/.test(await id('import-result').innerText()), 'the weather file is not named');
await id('import-result').scrollIntoViewIfNeeded();
await shot('diagnostics');
await id('model-geometry').waitFor();
ok(/surfaces of every zone close/.test(await id('enclosure-summary').innerText()), 'the zones do not close');
const zone = await page.locator('.geometry-zones button').first();
await zone.click();
await id('model-geometry').scrollIntoViewIfNeeded();
await shot('geometry');
ok((await get('/api/model/identity')).sha256 === start.sha256, 'looking at a model made it active');
await id('import-stage').click();
await publish();
const fresh = await get('/api/model/identity');
ok(fresh.sha256 !== start.sha256, 'publishing changed nothing');
await shot('published');

// One surface gets points, chosen by name.
const wall = (await get('/api/model/geometry')).surfaces.find((s) => s.type === 'Wall' && s.boundary === 'Outdoors');
await models('equipment');
await id('point-choice').waitFor();
await page.getByLabel('Choose', { exact: true }).check();
await page.getByLabel('Also by name, one in a line').fill(wall.name);
await page.waitForFunction(() => /^1 surfaces?, 2 of at most 2000 points/.test(document.querySelector('[data-testid=point-cost]')?.innerText ?? ''));
await id('point-choice').scrollIntoViewIfNeeded();
await shot('points');
await id('point-save').click();
for (let i = 0; i < 20 && (await get('/api/model/points')).surfaces !== 1; i++) await page.waitForTimeout(250);
ok((await get('/api/model/points')).surfaces === 1, 'the surface was not taken');
await models('hvac');
await id('flow').waitFor();
ok(await id('flow-missing').count() === 0, 'the drawing has open ends');
await shot('schematic');

// It runs from the page, and the chosen surface has both temperatures.
await page.goto(`${base}/viewer/`);
await id('tab-live').click();
await id('clock-fast').click();
await id('start').click();
let run;
for (let i = 0; i < 240; i++) { [run] = await get('/api/runs?limit=1'); if (run && (run.finished || run.status === 'failed')) break; await page.waitForTimeout(500); }
ok(run?.finished && !run.error_text && run.step_index === 1440, `the run is ${run?.status} after ${run?.step_index} minutes`);
const points = (await get(`/api/runs/${run.run_id}/points`)).filter((p) => (p.label ?? '').toLowerCase().includes(wall.name.toLowerCase()));
ok(points.length === 2, `${points.length} points for the chosen surface`);
await id('building-view').getByTestId('model-geometry').waitFor();
await page.waitForTimeout(1500);
await id('building-view').locator('.geometry-zones button').first().click();
await page.waitForTimeout(1500); // long enough for the page to ask again which model is active
ok(/Only .+; choose it again/.test(await id('building-view').innerText()), 'a chosen zone does not choose its values');
await shot('simulated');

// A recording is compared with it, made as an engineer makes it: file, first minute, start.
await id('tab-forecast').click();
await id('fc-new').click();
await id('fc-file').setInputFiles(file('fresh.jsonl'));
await page.getByText(/readings/).first().waitFor({ timeout: 60000 });
await id('fc-first').fill('2026-01-20T00:00:00-06:00');
await id('fc-minutes').fill('60');
await id('fc-lead').fill('120');
await id('fc-start').click();
await id('fc-tags').getByText('Finished').waitFor({ timeout: 300000 });
const [forecast] = (await get('/api/forecasts')).forecasts;
await id('tab-compare').click();
await id('cmp-source').selectOption(`replay:${forecast.forecast_id}`);
await page.locator('.cmp-canvas canvas').waitFor();
await id('cmp-table').waitFor();
ok(/synthetic/.test(await id('cmp-mode').innerText()), 'the comparison does not say that its sensors are synthetic');
await shot('side-by-side');

// After a reload everything is still there.
await page.reload();
await id('tab-compare').click();
await id('cmp-source').selectOption(`replay:${forecast.forecast_id}`);
await id('cmp-table').waitFor();
ok(await id('cmp-table').locator('tbody tr').count() > 10, 'the comparison is gone after a reload');
ok((await get('/api/model/identity')).sha256 === fresh.sha256, 'another model is active after a reload');
ok((await get('/api/model/points')).surfaces === 1, 'the chosen surface is forgotten');
await shot('after-reload');
console.log('the first way is done');

// The second way: a model that somebody else has calibrated. A claim is not a proof, and the proof stays with the model.
await models('import');
await page.locator('input[name=kind]').nth(1).check();
await id('import-model').setInputFiles(file('calibrated.idf'));
await id('import-weather').setInputFiles(file('calibrated.epw'));
await page.getByLabel('Bills, meter data or reports').setInputFiles(file('bills.json'));
await page.getByLabel('NMBE the supplier states (%)').fill('1.5');
await page.getByLabel('CV(RMSE) the supplier states (%)').fill('4.0');
await id('import-send').click();
await id('import-result').waitFor({ timeout: 60000 });
ok(/declared/.test(await id('import-result').innerText()), 'a claim is not shown as one');
const brought = (await get('/api/model/imports')).imports.find((d) => d.kind === 'calibrated');
await shot('claimed');
const bills = JSON.parse(readFileSync(file('bills.json'), 'utf8'));
await get(`/api/model/imports/${brought.id}/verify-calibration`, { monthly_kwh: bills.monthly_kwh, parameters: 2 });
const openIt = async () => { await models('import'); await page.locator('button.wb-link').filter({ hasText: brought.title || brought.model_file }).first().click(); await id('import-receipts').waitFor(); };
await openIt();
const proof = await id('import-receipts').locator('tbody').innerText();
ok(/yes/.test(proof), `the repeated year does not agree: ${proof}`);
await id('import-receipts').scrollIntoViewIfNeeded();
await shot('repeated');
await id('import-stage').click();
await publish();
const judge = async () => (await get('/api/model/export')).score;
const score = await judge();
ok(score.status === 'verified' && score.applies === true, `after publishing the score is ${score.status}`);
await openIt();
ok(await id('import-receipts').locator('tbody').innerText() === proof, 'the proof changed after publishing');
await id('tab-gl14').click();
await id('gl14-own').locator('table').waitFor();
const own = await id('gl14-own').innerText(), found = brought && (await judge()).evidence.verified;
ok(own.includes(`${Math.abs(found.nmbe_pct).toFixed(2)} %`) && own.includes('repeated here on'), 'the page does not show the score of this model');
ok(await id('gl14-example').getAttribute('open') === null, 'the numbers of the bundled house stand beside another model');
await shot('score');

// A change of the text ends the score. Going back brings it back, with the same proof.
const before = await get('/api/model/identity');
const changed = await get('/api/model/physics/stage', { changes: [{ id: 'timestep', value: 12 }] });
await get(`/api/model/candidates/${changed.id ?? changed.candidate.id}/check`, {});
await get(`/api/model/candidates/${changed.id ?? changed.candidate.id}/publish`, {});
ok((await judge()).applies === false, 'the old score still counts for a changed model');
await models('history');
await page.locator('[data-testid^=revert-]').first().click();
await id('revert-confirm').click();
for (let i = 0; i < 40 && (await get('/api/model/identity')).sha256 !== before.sha256; i++) await page.waitForTimeout(500);
ok((await get('/api/model/identity')).sha256 === before.sha256, 'the way back did not bring the calibrated text');
ok((await judge()).status === 'verified', 'the score did not come back with its text');
await openIt();
ok(await id('import-receipts').locator('tbody').innerText() === proof, 'the proof changed on the way back');
await shot('way-back');
await browser.close();
ok(outside.size === 0, `the page asked other computers: ${[...outside]}`);
console.log(problems.length ? `FAIL: ${problems.length} of ${checks} checks` : `PASS: ${checks} checks`);
process.exit(problems.length ? 1 : 0);
