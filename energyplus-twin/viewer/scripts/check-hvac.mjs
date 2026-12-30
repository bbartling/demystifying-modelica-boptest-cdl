// Diagrams, questions and points of a large made-up building in a real browser, against a TEST server that has examples/buildings office published and one winter run.
//   node scripts/check-hvac.mjs <test server> <folder for pictures>
// It changes the choice of points and the places of boxes on that server.
import { mkdirSync } from 'node:fs';
import path from 'node:path';
import { chromium } from '@playwright/test';

const [base, shots] = process.argv.slice(2);
if (!shots) throw new Error('usage: check-hvac.mjs <test server> <folder for pictures>');
mkdirSync(shots, { recursive: true });
const args = process.env.BROWSER_GPU ? [] : ['--use-angle=swiftshader', '--enable-unsafe-swiftshader'];
const browser = await chromium.launch({ channel: process.env.BROWSER_CHANNEL || undefined, args });
const problems = [];
let checks = 0;
const ok = (is, text) => { checks++; if (!is) { problems.push(text); console.log('PROBLEM', text); } };
const page = await (await browser.newContext({ viewport: { width: 1440, height: 1000 } })).newPage();
page.setDefaultTimeout(20000);
page.on('pageerror', (e) => ok(false, `exception: ${e.message}`));
page.on('console', (m) => { if (m.type() === 'error') ok(false, `console: ${m.text()}`); });
const id = (name) => page.getByTestId(name);
const shot = async (name) => {
  for (const [size, w, h] of [['desktop', 1440, 1000], ['phone', 390, 844]]) {
    await page.setViewportSize({ width: w, height: h });
    await page.waitForTimeout(400);
    const wide = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
    ok(wide <= 0, `${name} ${size}: the page is ${wide} px too wide`);
    await page.screenshot({ path: path.join(shots, `${name}-${size}.png`), fullPage: true });
  }
  await page.setViewportSize({ width: 1440, height: 1000 });
};
const get = async (p) => (await fetch(base + p)).json();
const open = async (pane) => { await page.goto(`${base}/viewer/`); await id('tab-models').click(); await id(`models-${pane}`).click(); };
const flow = await get('/api/model/flow');
const boxes = () => page.locator('.flow-box').count();

// 1. Every system, folded: few boxes for 64 terminals, and no invented connection.
await open('hvac');
await id('flow').waitFor();
ok(await id('flow-network').count() === flow.networks.length, 'not every system has a button');
for (let i = 0; i < flow.networks.length; i++) {
  await id('flow-network').nth(i).click();
  await page.waitForTimeout(150);
  ok(await boxes() <= 16, `${flow.networks[i].name}: ${await boxes()} boxes although repeats are folded`);
  ok(await id('flow-missing').count() === 0, `${flow.networks[i].name}: open ends in a whole model`);
  await shot(`flow-${flow.networks[i].medium.replace(/ /g, '-')}-${i}`);
}

// 2. The keyboard follows the air, opens a group, and comes to a zone in 3D.
await id('flow-network').first().click();
await page.locator('.flow-box').first().focus();
await page.keyboard.press('Enter');
let seen = new Set();
for (let i = 0; i < 14; i++) { seen.add(await page.evaluate(() => document.activeElement?.getAttribute('data-box'))); await page.keyboard.press('ArrowRight'); await page.waitForTimeout(40); }
ok(seen.size >= 5, `the arrow keys reached only ${seen.size} boxes`);
const folded = await boxes();
await page.locator('.flow-box.many').first().click();
await id('flow-unfold').click();
ok(await boxes() > folded, 'the group did not open');
await page.locator('.flow-box', { has: page.locator('.flow-sub', { hasText: /^zone$/ }) }).first().click();
await page.getByRole('button', { name: 'Show its zone in 3D' }).click();
await id('model-geometry').waitFor();
await shot('flow-open');

// 3. A moved box stays after a reload, and the connections are the same.
await page.getByRole('button', { name: 'Fold repeats again' }).click();
await page.getByRole('button', { name: 'Move boxes' }).click();
const wires = await page.locator('.flow-wire').count();
await page.locator('.flow-box').first().focus();
for (let i = 0; i < 4; i++) await page.keyboard.press('Shift+ArrowDown');
await page.getByRole('button', { name: 'Save places' }).click();
await page.waitForFunction(() => document.querySelector('.flow-bar button:disabled'));
ok(Object.keys((await get('/api/model/flow')).places).length === 1, 'the place was not kept');
await open('hvac');
await id('flow').waitFor();
ok(await page.locator('.flow-wire').count() === wires, 'moving a box changed a connection');
await page.getByRole('button', { name: 'Move boxes' }).click();
await page.getByRole('button', { name: 'Automatic places' }).click();
await page.waitForTimeout(500);
ok(Object.keys((await get('/api/model/flow')).places).length === 0, 'the automatic drawing did not come back');

// 4. Questions, first from the text and then with the run.
const run = (await get('/api/runs?limit=5')).find((r) => r.step_index >= 60);
await id('question').first().waitFor();
ok(/Nothing after the air system can warm them/.test(await id('questions').innerText()), 'the zones without heat are not named');
await id('questions-run').selectOption(run.run_id);
await page.getByText(/In \d+ zone minutes of/).first().waitFor();
await page.locator('.flow-wire text').first().waitFor();
ok(/simulated/.test(await id('flow').innerText()), 'the values do not say where they come from');
await shot('questions');

// 5. Points: the cost before the choice, and a notice for the run that is active.
await open('equipment');
await id('point-choice').waitFor();
await page.getByRole('radio', { name: 'Choose' }).check();
await page.getByText(/^Choose at least one/).waitFor();
ok(await id('point-save').isDisabled(), 'an empty choice can be saved');
await page.getByRole('checkbox', { name: /^south/ }).check();
await page.getByRole('checkbox', { name: /only outside walls/ }).check();
await page.getByText(/64 surfaces, 128 of at most 2000 points/).waitFor();
await shot('points');
await id('point-save').click();
await id('point-restart').waitFor();
ok((await get('/api/model/points')).points === 128, 'the choice was not kept');

// 6. After the building was exchanged, the page asks and maps nothing.
await open('history');
const old = page.locator('[data-testid^="ids-"]').last();
await old.click();
await id('id-changes').waitFor();
ok(/Nothing is mapped by itself/.test(await id('id-changes').innerText()), 'the page does not say that nothing is mapped');
await shot('ids');

// 7. The drawing page of a building without a house drawing shows the run.
await page.goto(`${base}/viewer/`);
await id('tab-schematic').click();
await id('flow').waitFor();
ok(await page.locator('.flow-wire text').count() === 0, 'values are shown before a run');
await id('start').click();
await page.locator('.flow-wire text').first().waitFor({ timeout: 180000 });
ok(/simulated/.test(await id('flow').innerText()), 'the schematic does not say that its values are simulated');
await shot('schematic-with-values');
await browser.close();
console.log(problems.length ? `${problems.length} of ${checks} checks failed` : `all ${checks} checks passed`);
process.exit(problems.length ? 1 : 0);
