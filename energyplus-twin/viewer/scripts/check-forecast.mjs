// Drives the forecast tab in a real browser against a running server with an empty store.
//   node scripts/check-forecast.mjs http://127.0.0.1:5010 out-folder ../examples/two_zone/two_zone.idf trace.jsonl desktop|phone 2026-07-15T00:00:00-06:00 1440
import { readFileSync } from 'node:fs';
import { chromium } from '@playwright/test';

const [base, out, idf, trace, size = 'desktop', first, minutes = '240', lead = '720'] = process.argv.slice(2);
const phone = size === 'phone';
const problems = [];
const say = (text) => problems.push(`${size}: ${text}`);
const api = async (path, body) => {
  const r = await fetch(base + path, body === undefined ? {} : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  if (!r.ok) throw new Error(`${path}: ${r.status} ${await r.text()}`);
  return r.json();
};

const brought = await api('/api/model/imports', { kind: 'fresh', model: { name: 'two_zone.idf', text: readFileSync(idf, 'utf8') } });
const candidate = await api(`/api/model/imports/${brought.id}/candidate`, {});
await api(`/api/model/candidates/${candidate.id}/check`, {});
await api(`/api/model/candidates/${candidate.id}/publish`, {});

const browser = await chromium.launch({ channel: process.env.BROWSER_CHANNEL || undefined, args: process.env.BROWSER_GPU ? [] : ['--use-angle=swiftshader', '--enable-unsafe-swiftshader'] });
const page = await browser.newPage({ viewport: phone ? { width: 390, height: 844 } : { width: 1440, height: 900 }, hasTouch: phone });
let quiet = false; // while the connection is cut on purpose
page.on('console', (m) => { if (m.type() === 'error' && !quiet) say(`console: ${m.text().slice(0, 200)}`); });
page.on('pageerror', (e) => say(`page error: ${e.message}`));
const id = (x) => page.getByTestId(x);
const wide = async (where) => {
  const extra = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
  if (extra > 1) say(`${where} is ${extra} px wider than the screen`);
};
const shot = (name) => page.screenshot({ path: `${out}/${size}-forecast-${name}.png`, fullPage: true });

try {
  await page.goto(`${base}/viewer/`);
  await id('tab-forecast').click();
  await id('fc-new').click();
  await id('fc-file').setInputFiles(trace);
  await page.getByText(/readings/).first().waitFor({ timeout: 60000 });
  await id('fc-first').fill(first);
  await id('fc-minutes').fill(minutes);
  await id('fc-lead').fill(lead);
  await id('fc-start').click();
  await id('fc-tags').getByText('Finished').waitFor({ timeout: 120000 });
  await id('fc-plot').waitFor({ timeout: 30000 });
  await id('fc-evidence').waitFor();
  for (const word of ['Forecast', 'Synthetic data, no real building']) if (!(await id('fc-tags').innerText()).includes(word)) say(`the tags do not say ${word}`);
  await wide('the page');
  await shot('start');

  // Keyboard only: the minute, a place of the schematic, the evidence.
  await id('fc-minute').focus();
  const before = await id('fc-evidence').locator('h4').innerText();
  for (let i = 0; i < 30; i++) await page.keyboard.press('ArrowRight');
  await page.waitForFunction((t) => document.querySelector('[data-testid=fc-evidence] h4')?.textContent !== t, before, { timeout: 5000 }).catch(() => say('the arrow keys do not move the minute'));
  const nodes = id('fc-schematic').locator('.fc-node');
  if (await nodes.count() < 6) say(`the schematic has only ${await nodes.count()} parts`);
  const zone = nodes.filter({ has: page.locator('title', { hasText: /^Zone B$/ }) });
  await zone.focus();
  await page.keyboard.press('Enter');
  if (await id('fc-point').inputValue() !== 'ZB-T') say(`choosing Zone B shows ${await id('fc-point').inputValue()}`);
  await id('fc-evidence').locator('summary').click();
  await page.waitForTimeout(400);
  await shot('evidence');
  await wide('the page with evidence');

  // The answer for a point chosen before must not land under the point chosen now.
  let slow;
  await page.route('**/series?point=ZA-FLOW', async (route) => { slow = route; });
  await id('fc-point').selectOption('ZA-FLOW');
  await page.waitForTimeout(200);
  await id('fc-point').selectOption('AHU-SAT');
  await id('fc-plot').waitFor();
  await slow?.continue();
  await page.waitForTimeout(600);
  if (!(await id('fc-plot').getAttribute('aria-label')).startsWith('AHU-SAT')) say('a late answer replaced the chosen point');

  // No connection: say so and keep the last answer.
  quiet = true;
  await page.route('**/api/forecasts', (route) => route.abort());
  await id('fc-lost').waitFor({ timeout: 15000 }).catch(() => say('a lost server is not shown'));
  if (!(await id('fc-plot').isVisible())) say('the last answer disappeared');
  await page.unroute('**/api/forecasts');
  await id('fc-lost').waitFor({ state: 'detached', timeout: 15000 }).catch(() => say('the message stays after the server is back'));
  await page.route('**/api/forecasts', (route) => (route.request().method() === 'GET' ? route.continue() : route.fulfill({ status: 401, contentType: 'application/json', body: '{"error":"unauthorized","detail":"send a token"}' })));
  if (!(await id('fc-file').isVisible())) await id('fc-new').click();
  await id('fc-start').click();
  await page.locator('.fc .wb-problem').first().waitFor({ timeout: 5000 }).catch(() => say('a refused start gives no reason'));
  quiet = false;
  await page.getByRole('button', { name: 'Light' }).click().catch(() => say('no light theme'));
  await shot('light');
} catch (e) {
  say(String(e).slice(0, 500));
  await shot('failed').catch(() => undefined);
}
await browser.close();
console.log(problems.length ? problems.join('\n') : 'no problems found');
process.exit(problems.length ? 1 : 0);
