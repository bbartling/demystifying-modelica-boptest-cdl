// Drives the pages of a running TEST server in a real browser and fails on overflow, cut-off text, small targets or console errors.
//   node scripts/check-pages.mjs http://127.0.0.1:5077 shots [two_zone.idf] [desktop|phone]
// It changes the models of that server: imports, publishes, reverts. Never point it at a server you use.
import { mkdirSync } from 'node:fs';
import { chromium } from '@playwright/test';

const [base, shots, idf, only] = process.argv.slice(2);
if (!base || !shots) throw new Error('usage: check-pages.mjs <test server> <folder for pictures> [model.idf] [desktop|phone]');
mkdirSync(shots, { recursive: true });
// Software rendering works without a graphics card, but it takes the processor from EnergyPlus. BROWSER_GPU=1 uses the card.
const args = process.env.BROWSER_GPU ? [] : ['--use-angle=swiftshader', '--enable-unsafe-swiftshader'];
const browser = await chromium.launch({ channel: process.env.BROWSER_CHANNEL || undefined, args });
const problems = [];

async function inspect(page, label) {
  await page.waitForTimeout(150);
  await page.screenshot({ path: `${shots}/${label}.png` });
  const found = await page.evaluate(() => {
    const out = [];
    const root = document.documentElement;
    if (root.scrollWidth > root.clientWidth + 1) out.push(`page is ${root.scrollWidth - root.clientWidth}px too wide`);
    const inScroller = (e) => { for (let p = e.parentElement; p; p = p.parentElement) if (/auto|scroll/.test(getComputedStyle(p).overflowX) && p.scrollWidth > p.clientWidth && p.matches('.wb-scroll, .wb-diff, pre, .weather-path')) return true; return false; };
    for (const e of document.querySelectorAll('.wb *, .models-tab *, .heat-transfer *, .bar *')) {
      const box = e.getBoundingClientRect();
      if (!box.width || !box.height || inScroller(e)) continue;
      if (box.right > root.clientWidth + 1) out.push(`${e.tagName}.${e.className} ends at ${Math.round(box.right)}: ${(e.textContent || '').slice(0, 40)}`);
      if (e.children.length === 0 && e.scrollWidth > e.clientWidth + 1 && getComputedStyle(e).overflowX === 'hidden') out.push(`cut off: ${(e.textContent || '').slice(0, 50)}`);
      if (matchMedia('(max-width: 760px)').matches && e.matches('.wb button:not(.wb-link), .wb select') && box.height < 43) out.push(`small target ${Math.round(box.height)}px: ${(e.textContent || '').slice(0, 30)}`);
    }
    return [...new Set(out)].slice(0, 8);
  });
  for (const f of found) problems.push(`${label}: ${f}`);
}

async function open(size, theme = 'dark') {
  const context = await browser.newContext({ viewport: size, deviceScaleFactor: 1, colorScheme: theme });
  const page = await context.newPage();
  page.setDefaultTimeout(20000);
  page.on('console', (m) => { if (m.type() === 'error') problems.push(`console: ${m.text()}`); });
  page.on('pageerror', (e) => problems.push(`exception: ${e.message}`));
  page.on('response', async (r) => { if (r.status() >= 400) problems.push(`${r.status()} ${r.request().method()} ${r.url().replace(base, '')}: ${(await r.text().catch(() => '')).slice(0, 200)}`); });
  await page.goto(`${base}/viewer/`);
  await page.getByTestId('tab-live').waitFor();
  await page.getByTestId('unit-toggle').waitFor();
  return page;
}
const id = (page, name) => page.getByTestId(name);

for (const [name, size] of [['desktop', { width: 1440, height: 900 }], ['phone', { width: 390, height: 844 }]].filter(([n]) => !only || n === only)) {
  const page = await open(size);
  await id(page, 'tab-live').click(); // the engineering workspace opens with its models
  await page.waitForTimeout(1500);
  await inspect(page, `${name}-live`);
  await id(page, 'tab-schematic').click();
  await inspect(page, `${name}-schematic`);

  // Physics: read, change, look at the difference, stage, check, discard.
  await id(page, 'tab-heat').click();
  await id(page, 'physics').waitFor();
  await inspect(page, `${name}-physics`);
  for (const s of ['inside', 'outside', 'zone_air', 'room_air', 'airflow', 'solar', 'solver', 'weather']) {
    await id(page, `section-${s}`).click();
    const more = page.getByText(/^Show \d+ advanced/);
    if (await more.count()) await more.click();
    await id(page, `section-${s}`).scrollIntoViewIfNeeded();
    await inspect(page, `${name}-physics-${s}`);
  }
  await id(page, 'section-inside').click();
  await id(page, 'input-inside_convection').selectOption('AdaptiveConvectionAlgorithm');
  await id(page, 'preview').click();
  await id(page, 'difference').waitFor();
  await id(page, 'changes').scrollIntoViewIfNeeded();
  await inspect(page, `${name}-physics-difference`);
  await id(page, 'section-experiments').click();
  const [started] = await Promise.all([page.waitForResponse((r) => r.request().method() === 'POST' && r.url().endsWith('/api/experiments')), id(page, 'experiment-start').click()]);
  const mine = (await started.json()).id; // the page of the size before left a result, which goes when this one comes
  await page.waitForFunction(async (key) => (await (await fetch(`/api/experiments/${key}`)).json()).state === 'done', mine, { timeout: 60000, polling: 500 });
  await page.waitForTimeout(3000);
  await id(page, 'experiment-result').waitFor({ timeout: 30000 });
  await page.getByText('All numbers').click();
  await id(page, 'experiment-result').scrollIntoViewIfNeeded();
  await inspect(page, `${name}-experiment`);
  await id(page, 'preview').click();
  await id(page, 'stage').click();
  await id(page, 'candidate-check').click();
  await id(page, 'candidate-result').waitFor({ timeout: 30000 });
  await id(page, 'candidate').scrollIntoViewIfNeeded();
  await inspect(page, `${name}-physics-candidate`);
  await id(page, 'candidate-discard').click();
  await page.getByText('The active model did not change').waitFor();
  await page.getByText('Profiles: starting points').click();
  await page.getByText('Profiles: starting points').scrollIntoViewIfNeeded();
  await inspect(page, `${name}-profiles`);
  await id(page, 'answers-open').click();
  await id(page, 'answer-high_mass').click();
  await inspect(page, `${name}-answers`);
  await id(page, 'sensor-height_m').fill('1,5');
  await id(page, 'sensor-ask').click();
  await page.getByText('Still needed:').waitFor();
  await id(page, 'sensor-answer').scrollIntoViewIfNeeded();
  await inspect(page, `${name}-sensor`);
  await id(page, 'answers-open').click();
  await page.getByText('What this model says about itself').click();
  await page.getByText('What this model says about itself').scrollIntoViewIfNeeded();
  await inspect(page, `${name}-facts`);

  // Models: import, publish, equipment, history, revert.
  await id(page, 'tab-models').click();
  await id(page, 'models-import').click();
  await inspect(page, `${name}-import`);
  if (idf) {
    await id(page, 'import-model').setInputFiles(idf);
    await id(page, 'import-send').click();
    await id(page, 'import-stage').click();
    await id(page, 'import-stage').waitFor({ state: 'detached' });
    await page.waitForLoadState('networkidle');
    await id(page, 'candidate-check').last().click();
    await id(page, 'candidate-result').last().waitFor({ timeout: 30000 });
    await inspect(page, `${name}-import-checked`);
    await id(page, 'candidate-publish').last().click();
    await id(page, 'candidate-confirm').last().click();
    await page.getByText('Published. It is the active model now.').waitFor({ timeout: 30000 });
  }
  await id(page, 'models-equipment').click();
  await id(page, 'equipment').waitFor();
  await inspect(page, `${name}-equipment`);
  await id(page, 'models-history').click();
  await id(page, 'history').waitFor();
  if (idf) {
    await page.getByRole('button', { name: 'Difference' }).first().click();
    await page.locator('.wb-diff').waitFor();
    await inspect(page, `${name}-history`);
    await page.locator('[data-testid^="revert-"]').first().click();
    await id(page, 'revert-confirm').click();
    await page.getByText('Yes, go back').waitFor({ state: 'detached', timeout: 30000 });
    await page.getByRole('button', { name: /Checking/ }).waitFor({ state: 'detached', timeout: 30000 });
  } else await inspect(page, `${name}-history`);

  // The model changes while the page is open: no picture and no value of the house may stay on another building.
  if (idf) {
    await id(page, 'tab-live').click();
    await id(page, 'model-line').waitFor();
    const say = async (m) => problems.push(`${name}: ${m}`);
    const publishSelf = async (path, body) => page.evaluate(async ([p, b]) => (await fetch(p, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(b) })).ok, [path, body]);
    const history = await page.evaluate(async () => (await fetch('/api/model/history')).json());
    const other = history.versions.map((v) => v.id).find((v) => v !== history.active_version_id); // the house is active again here
    await page.locator('canvas').first().waitFor({ timeout: 15000 }).catch(() => say('the house has no drawing'));
    await inspect(page, `${name}-model-house`);
    if (!other || !(await publishSelf('/api/model/revert', { version_id: other }))) await say('could not switch the model for the test');
    await id(page, 'building-view').waitFor({ timeout: 15000 });
    if (await page.locator('canvas').count() !== await id(page, 'building-view').locator('canvas').count()) await say('the drawing of the house stayed on another building');
    await inspect(page, `${name}-model-switched`);
    await id(page, 'tab-schematic').click();
    await id(page, 'flow').waitFor(); // its own air and water, from its text
    if (await id(page, 'schematic-tab').count()) await say('the schematic of the house stayed on another building');
    await id(page, 'tab-live').click();
    await id(page, 'start').click();
    await page.getByText('Simulated by EnergyPlus in run').waitFor({ timeout: 30000 });
    await inspect(page, `${name}-model-switched-values`);
    if (await id(page, 'stop').count()) await id(page, 'stop').click();
    await id(page, 'start').waitFor({ timeout: 30000 });
    if (!(await publishSelf('/api/model/revert', { version_id: 'baseline' }))) await say('could not switch back');
    await id(page, 'building-view').waitFor({ state: 'detached', timeout: 15000 });
    await page.locator('canvas').first().waitFor();
  }

  // Runs: one short run through the page, then its exact repetition.
  await id(page, 'tab-live').click();
  await id(page, 'clock-fast').click();
  await id(page, 'start').click();
  await id(page, 'stop').waitFor();
  await page.waitForFunction(() => parseFloat(document.querySelector('[data-testid="progress-text"]')?.textContent ?? '0') > 1, null, { timeout: 30000 });
  await inspect(page, `${name}-running`);
  if (await id(page, 'stop').count()) await id(page, 'stop').click();
  await id(page, 'start').waitFor({ timeout: 30000 });
  await id(page, 'tab-models').click();
  await id(page, 'models-runs').click();
  await page.locator('[data-testid="runs"] .wb-link').first().click();
  await id(page, 'control').locator('summary').click();
  await id(page, 'reproduce').click();
  await id(page, 'reproduce-result').waitFor({ timeout: 30000 });
  await id(page, 'run-detail').scrollIntoViewIfNeeded();
  await inspect(page, `${name}-run-repeated`);
  await id(page, 'models-topology').click();
  await inspect(page, `${name}-topology`);
  await id(page, 'tab-gl14').click();
  if (name === 'desktop' || only) { // a year is simulated once; the other sizes show the same answer
    await id(page, 'fresh-choice').selectOption('both');
    await id(page, 'fresh-start').click();
  }
  await id(page, 'fresh-result').waitFor({ timeout: 300000 });
  if (!/repeats the stored score: every month/.test(await id(page, 'fresh-repeats').innerText())) problems.push(`${name}: the fresh year does not repeat the stored score`);
  await page.waitForTimeout(500);
  await inspect(page, `${name}-guideline14`);
  await id(page, 'theme-toggle').click();
  await id(page, 'tab-heat').click();
  await id(page, 'physics').waitFor();
  await inspect(page, `${name}-physics-light`);
  await page.context().close();
}
await browser.close();
console.log(problems.length ? problems.join('\n') : 'no problems found');
process.exitCode = problems.length ? 1 : 0;
