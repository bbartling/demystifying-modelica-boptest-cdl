// Walks the operator page in a real browser from a made fault to its evidence, and stops and starts the server on the way.
//   python scripts/make-operator-days.py days
//   node scripts/check-operator.mjs 5091 shots days [desktop|phone|both] -- <command that serves an EMPTY store on that port, and the same store again later>
// BROWSER_CHANNEL=msedge uses the installed browser. FIT=1 also fits the bills, which takes minutes. It changes the models of that server.
import { execFileSync, spawn } from 'node:child_process';
import { randomBytes } from 'node:crypto';
import { mkdirSync, readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { chromium } from '@playwright/test';

const split = process.argv.indexOf('--');
const [port, out, days, only = 'both'] = process.argv.slice(2, split), command = process.argv.slice(split + 1);
if (split < 0 || !days || !command.length) throw new Error('usage: check-operator.mjs <port> <pictures> <days> [desktop|phone|both] -- <serve command>');
mkdirSync(out, { recursive: true });
const base = `http://127.0.0.1:${port}`, problems = [], key = randomBytes(18).toString('hex');
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
let child, token = '';
const alive = () => fetch(`${base}/health`).then((r) => r.ok, () => false);
async function start(env = {}) {
  if (await alive()) throw new Error(`something else already answers on port ${port}`);
  token = env.TWIN_API_KEY ?? '';
  child = spawn(command[0], command.slice(1), { env: { ...process.env, ...env }, stdio: ['ignore', 'ignore', 'inherit'] });
  for (let i = 0; i < 200; i++) { if (await alive()) return; await wait(200); }
  throw new Error('the server did not start');
}
/** Only what start() began, and what that process began itself. */
async function stop() {
  if (!child) return;
  if (process.platform === 'win32') { try { execFileSync('taskkill', ['/PID', String(child.pid), '/T', '/F'], { stdio: 'ignore' }); } catch { /* it has ended */ } } else child.kill();
  child = undefined;
  for (let i = 0; i < 50 && (await alive()); i++) await wait(100);
  if (await alive()) throw new Error('the server is still there after its process was stopped');
}
const api = async (path, body) => {
  const r = await fetch(base + path, { headers: { 'Content-Type': 'application/json', ...(token ? { Authorization: `Bearer ${token}` } : {}) }, ...(body === undefined ? {} : { method: 'POST', body: JSON.stringify(body) }) });
  if (!r.ok) throw new Error(`${path}: ${r.status} ${await r.text()}`);
  return r.json();
};
const begin = async (name, day) => {
  const trace = await api('/api/traces', { text: readFileSync(`${days}/${name}.jsonl`, 'utf8'), name });
  return api('/api/forecasts', { trace_id: trace.trace_id, title: name, first_issue_at: `2026-07-${day}T00:00:00-06:00`, intervals: 1440, lead_in_minutes: 720 });
};
const finished = async (f) => {
  for (let i = 0; i < 600; i++) {
    const now = await api(`/api/forecasts/${f.forecast_id}`);
    if (now.state === 'done') return now;
    if (now.state === 'failed') throw new Error(now.error);
    await wait(500);
  }
  throw new Error('a forecast did not finish');
};

/** Overflow and contrast of everything that is on the page now. */
function inspect() {
  const found = [], root = document.documentElement, dot = document.createElement('canvas').getContext('2d', { willReadFrequently: true });
  if (root.scrollWidth > root.clientWidth + 1) found.push(`the page is ${root.scrollWidth - root.clientWidth} px too wide`);
  const page = document.querySelector('.op');
  if (page && page.scrollWidth > page.clientWidth + 1) found.push(`the content is ${page.scrollWidth - page.clientWidth} px too wide`);
  const rgba = (color) => { dot.clearRect(0, 0, 1, 1); dot.fillStyle = color; dot.fillRect(0, 0, 1, 1); const [r, g, b, a] = dot.getImageData(0, 0, 1, 1).data; return [r, g, b, a / 255]; };
  const over = ([r, g, b, a], [x, y, z]) => [r * a + x * (1 - a), g * a + y * (1 - a), b * a + z * (1 - a), 1];
  const light = ([r, g, b]) => [r, g, b].map((v) => (v / 255 <= 0.03928 ? v / 255 / 12.92 : ((v / 255 + 0.055) / 1.055) ** 2.4)).reduce((s, v, i) => s + v * [0.2126, 0.7152, 0.0722][i], 0);
  const behind = (e) => { const all = []; for (let p = e; p; p = p.parentElement) { const c = rgba(getComputedStyle(p).backgroundColor); if (c[3]) all.push(c); if (c[3] === 1) break; } return all.reverse().reduce((under, c) => over(c, under), [255, 255, 255, 1]); };
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  let read = 0;
  while (walker.nextNode()) {
    const e = walker.currentNode.parentElement, text = walker.currentNode.data.trim();
    if (!text || !e.checkVisibility() || e.closest('title, option, style, script, :disabled, [disabled]') || !e.closest('.op, .bar, .error')) continue;
    const box = e.getBoundingClientRect();
    if (!box.width || !box.height) continue;
    read++;
    const style = getComputedStyle(e), back = behind(e);
    let seen = 1;
    for (let p = e; p; p = p.parentElement) seen *= Number(getComputedStyle(p).opacity);
    const ink = rgba(e.closest('svg') ? style.fill : style.color), a = light(over([ink[0], ink[1], ink[2], ink[3] * seen], back)), b = light(back), ratio = (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
    if (ratio < 4.5) found.push(`contrast ${ratio.toFixed(2)}: ${text.slice(0, 40)}`);
    const scroller = e.closest('.fc-scroll, .wb-scroll');
    if (box.right > root.clientWidth + 1 && !scroller) found.push(`ends outside the screen: ${text.slice(0, 40)}`);
  }
  if (read < 12) found.push(`only ${read} texts were found to check`);
  if (matchMedia('(max-width: 760px)').matches) for (const e of document.querySelectorAll('.op button, .op select, .op summary')) { const b = e.getBoundingClientRect(); if (b.height && b.height < 43) found.push(`small target ${Math.round(b.height)} px: ${e.textContent.slice(0, 30)}`); }
  return [...new Set(found)].slice(0, 12);
}

const args = process.env.BROWSER_GPU ? [] : ['--use-angle=swiftshader', '--enable-unsafe-swiftshader'];
const browser = await chromium.launch({ channel: process.env.BROWSER_CHANNEL || undefined, args });
const FAULT = 'fault';

async function journey(size, first) {
  const phone = size === 'phone', say = (text) => problems.push(`${size}: ${text}`), passed = [];
  const step = (text) => { passed.push(text); console.log(`${size}: ${text}`); };
  const context = await browser.newContext({ viewport: phone ? { width: 375, height: 812 } : { width: 1440, height: 900 }, hasTouch: phone, reducedMotion: phone ? 'reduce' : 'no-preference' });
  const page = await context.newPage();
  page.setDefaultTimeout(20000);
  let quiet = false; // while the connection is cut or a token refused on purpose
  const watch = (p) => {
    p.on('console', (m) => { if (m.type() === 'error' && !quiet) say(`console: ${m.text().slice(0, 200)}`); });
    p.on('pageerror', (e) => say(`page error: ${e.message}`));
    p.on('response', (r) => { if (r.status() >= 400 && !quiet) say(`${r.status()} ${r.request().method()} ${r.url().replace(base, '')}`); });
    p.on('requestfailed', (r) => { if (!quiet && r.failure()?.errorText !== 'net::ERR_ABORTED') say(`failed ${r.url().replace(base, '')}: ${r.failure()?.errorText}`); });
  };
  watch(page);
  const id = (x) => page.getByTestId(x), text = (x) => id(x).innerText();
  let shots = 0;
  const shot = async (name, whole = false) => {
    await page.getByText('Reading the minutes…').waitFor({ state: 'detached' });
    await page.waitForTimeout(250);
    for (const f of await page.evaluate(inspect)) say(`${name}: ${f}`);
    const file = `${out}/${size}-${String(++shots).padStart(2, '0')}-${name}.png`;
    if (!whole) return page.screenshot({ path: file });
    const view = page.viewportSize(), height = await page.evaluate(() => document.querySelector('.op').scrollHeight + document.querySelector('.bar').offsetHeight);
    await page.setViewportSize({ width: view.width, height: Math.min(height, 7000) });
    await page.waitForTimeout(400);
    await page.screenshot({ path: file });
    await page.setViewportSize(view);
  };
  const at = async (object) => {
    await page.waitForFunction((o) => document.querySelector('[data-testid=op-place]')?.dataset.id === o, object).catch(() => say(`${object} did not open`));
  };
  /** By keyboard only: the button of the place gets the focus and Enter opens it. */
  const follow = async (object) => {
    const button = page.locator(`.op-ways button[data-id="${object}"]`).first();
    if (!(await button.count())) return say(`no way to ${object} from ${await text('op-object')}`);
    await button.focus();
    await page.keyboard.press('Enter');
    await at(object);
    if (await page.evaluate(() => document.activeElement === document.body)) say(`the focus is lost on the way to ${object}`);
  };
  const minuteOf = () => page.evaluate(() => Number(new URLSearchParams(location.hash.split('?')[1]).get('minute')));

  try {
    // 1. Open: which building, and what kind of data.
    await page.goto(`${base}/viewer/`);
    await id('tab-operator').click();
    await id('op-facts').waitFor();
    if (first) {
      await id('op-no-reference').waitFor();
      await id('op-events').waitFor({ state: 'detached', timeout: 1000 }).catch(() => say('alarms without any healthy day'));
      const fault = await begin(FAULT, '14');
      await page.waitForFunction(() => [...document.querySelectorAll('[data-testid=op-forecast] option')].some((o) => /^fault/.test(o.textContent)));
      if (!(await id('op-forecast').evaluate((s) => s.selectedOptions[0].textContent)).startsWith('healthy')) say('a forecast that was started later took the place of the chosen one');
      await id('op-forecast').selectOption(fault.forecast_id);
      const ran = await id('op-running').waitFor({ timeout: 8000 }).then(() => true, () => false);
      if (ran) await shot('running');
      else if ((await api(`/api/forecasts/${fault.forecast_id}`)).state !== 'done') say('a running forecast is not shown as running');
      await finished(fault);
      await id('op-running').waitFor({ state: 'detached' });
      step(`forecast ${ran ? 'seen running, then ' : ''}finished`);
    }
    await page.waitForFunction(() => !document.querySelector('[data-testid=op-facts]').textContent.includes('…'));
    const facts = await text('op-facts'), model = (await api('/api/forecasts')).forecasts.at(-1).model;
    for (const word of ['Two Zone VAV', model.sha256.slice(0, 12), 'No score', 'Made data, no real building', 'ago', 'connected', 'Finished']) if (!facts.includes(word)) say(`the head does not say ${word}`);
    await id('op-place').waitFor();
    await shot('open');
    step('head');

    // 2. Name healthy days, by hand and not by the page.
    if (first) {
      if (!(await text('op-no-reference')).includes('at least two finished forecasts')) say('it does not say what is missing');
      const boxes = id('op-name-healthy').getByRole('checkbox');
      for (let i = 0; i < await boxes.count(); i++) await boxes.nth(i).check();
      await id('op-ref-title').fill('Three days in July');
      await id('op-ref-note').fill('Made without a fault');
      await shot('no-reference');
      await id('op-ref-save').click();
    }
    await id('op-event').first().waitFor({ timeout: 60000 });
    step('healthy days');

    // 3. Air system, coil, fan, terminal, zone and back.
    await at('air_loop:ahu');
    for (const o of ['cooling_coil_system:ahu_system', 'cooling_coil:ahu_cooling_coil', 'heating_coil:ahu_heating_coil', 'fan:ahu_supply_fan', 'splitter:ahu_zone_splitter', 'air_terminal:zone_b_vav_reheat', 'heating_coil:zone_b_reheat_coil', 'zone:zone_b']) await follow(o);
    if (!(await text('op-trail')).replace(/\s+/g, ' ').includes('Zone B Reheat Coil Zone B')) say('the way is not written down');
    await id('op-lacking').locator('summary').click();
    if (!/Needs an? .*sensor/.test(await text('op-lacking'))) say('it does not say which sensor would supply a missing value');
    if (!(await id('fc-schematic').evaluate((e) => { const n = e.querySelector('[aria-pressed="true"]').getBoundingClientRect(), w = (e.closest('.fc-scroll') ?? e).getBoundingClientRect(); return n.left >= w.left - 1 && n.right <= w.right + 1; }))) say('the chosen object is outside the part of the drawing that is seen');
    await shot('zone', true);
    await follow('mixer:ahu_zone_mixer');
    await id('op-back-one').click();
    await at('zone:zone_b');
    await page.goBack();
    await at('mixer:ahu_zone_mixer');
    await page.goForward();
    await at('zone:zone_b');
    step('equipment and back');

    // 4. Four lines and a cursor by keyboard and by pointer.
    await id('op-minute').waitFor();
    const lines = await id('op-chart').locator('path[fill=none]').evaluateAll((all) => all.map((p) => `${p.getAttribute('stroke-dasharray')} ${p.getAttribute('stroke-width')}`));
    if (new Set(lines).size !== 4) say(`the four lines differ only by colour: ${lines.join(', ')}`);
    for (const l of ['Forecast withheld: 31 min', 'Command expired: ', 'No usable reading: ']) if (!(await id('op-chart').locator('svg.fc-plot').textContent()).includes(l) || (await id('op-chart').locator('svg.fc-plot').textContent()).includes(`${l}none`)) say(`not marked: ${l}`);
    await id('op-minute').focus();
    const before = await text('op-now');
    for (let i = 0; i < 40; i++) await page.keyboard.press('ArrowLeft');
    await page.waitForFunction(() => { const k = new URLSearchParams(location.hash.split('?')[1]).get('minute'); return k && document.querySelector('[data-testid=op-place]')?.dataset.minute === k; }).catch(() => say('values and address are not of the minute of the cursor'));
    if (await text('op-now') === before) say('the arrow keys do not move the cursor');
    const plot = await id('op-chart').locator('svg.fc-plot').boundingBox(), byKey = await minuteOf();
    await page.mouse.click(plot.x + plot.width * 0.5, plot.y + 60);
    await page.waitForFunction((k) => new URLSearchParams(location.hash.split('?')[1]).get('minute') !== String(k), byKey).catch(() => say('the pointer does not move the cursor'));
    await page.waitForFunction(() => document.querySelector('[data-testid=fc-evidence] h4')?.textContent === document.querySelector('[data-testid=op-now] b')?.textContent).catch(() => say('the evidence is not of the minute of the cursor'));
    await id('op-table').locator('summary').click();
    const row = (await id('op-table').locator('tr.on').innerText()).split('\t').map((c) => c.trim());
    if (row[1] !== await text('op-at-measured') || row[3] !== await text('op-at-simulated')) say(`table and picture differ: ${row.join(' | ')}`);
    await id('op-table').scrollIntoViewIfNeeded();
    await shot('table');
    await id('op-table').locator('summary').click();
    step('cursor');
    const c = parseFloat(await text('op-at-measured'));
    await id('unit-F').click();
    const f = await text('op-at-measured');
    if (!/ °F$/.test(f) || Math.abs(parseFloat(f) - (c * 1.8 + 32)) > 0.02) say(`${c} °C is shown as ${f}`);
    if (/\d °C|\d K\b/.test(await page.locator('main').innerText())) say('some temperatures stayed in °C or K after °F was chosen');
    await shot('fahrenheit', true);
    await page.reload();
    await id('op-at-measured').waitFor();
    if (!/ °F$/.test(await text('op-at-measured'))) say('the choice of °F is gone after a reload');
    await id('unit-C').click();
    if (parseFloat(await text('op-at-measured')) !== c) say('going back to °C changed the reading');
    step('unit of temperatures');

    // An answer for an object that was left must not appear under the next one.
    const held = [];
    await page.route('**/equipment/fan*', (route) => { held.push(route); });
    const node = (name) => id('fc-schematic').locator('.fc-node').filter({ has: page.locator('title', { hasText: name }) });
    await node(/^AHU Supply Fan$/).click();
    await page.waitForTimeout(400);
    if (await id('op-place').count()) say('values of the last object stay under the name of the next one');
    await node(/^Zone A$/).click();
    await at('zone:zone_a');
    for (const route of held) await route.continue().catch(() => undefined);
    await page.waitForTimeout(600);
    if (await id('op-place').getAttribute('data-id') !== 'zone:zone_a' || await text('op-object') !== 'Zone A') say('a late answer replaced the chosen object');
    await page.unroute('**/equipment/fan*');
    step('late answer');

    // 5. An alert, its evidence, and the review apart from it.
    const event = id('op-event').filter({ hasText: 'ZB-T' }).first();
    await event.focus();
    await page.keyboard.press('Enter');
    await at('zone:zone_b');
    await id('op-next').waitFor();
    const detail = await text('op-event-detail');
    for (const word of ['Alarm', 'Healthy days allow', 'Model', 'Weather', 'dry bulb', 'readings used', 'left out', 'not known at the alarm']) if (!detail.includes(word)) say(`the alert does not name: ${word}`);
    if (!(await text('op-next')).includes('thermometer')) say('no next measurement');
    const alarm = Number(detail.match(/Minute (\d+)/)[1]);
    if (await minuteOf() !== alarm) say(`the cursor is at ${await minuteOf()}, not at the alarm minute ${alarm}`);
    if (await text('op-no-proof') !== 'A deviation is no proof of a fault.') say('the caution is missing');
    const review = await text('op-diagnosis');
    if (!review.includes('It is no alarm') || !review.includes('the cause can not be told')) say('the review is not named as made afterwards');
    await id('op-event-detail').scrollIntoViewIfNeeded();
    await shot('alert');
    await id('op-show-minute').click();
    await page.waitForFunction(() => { const e = document.querySelector('[data-testid=op-minute]'); return e && e === document.activeElement && e.getBoundingClientRect().top < innerHeight; }).catch(() => say('the alarm minute is not brought into view'));
    await shot('evidence');
    await id('op-diagnosis').scrollIntoViewIfNeeded();
    await shot('review');
    step('alert, evidence and review');

    // 6. The real shape with the chosen zone.
    const shape = id('model-geometry');
    await shape.scrollIntoViewIfNeeded();
    await shape.locator('canvas').waitFor();
    if (await shape.getAttribute('data-version') !== model.version_id) say('the drawing is of another model');
    if (await shape.locator('[aria-pressed=true]').innerText() !== 'Zone B') say('the drawing does not follow the selection');
    await shot('geometry');
    await shape.getByRole('button', { name: 'Zone A' }).click();
    await at('zone:zone_a');
    if (await id('fc-schematic').locator('.fc-node[aria-pressed=true] title').textContent() !== 'Zone A') say('the schematic does not follow the drawing');
    await event.click();
    await event.click();
    await at('zone:zone_b');
    step('geometry');

    // 7. The address alone brings everything back.
    await page.waitForTimeout(400);
    const address = page.url(), told = await text('op-now');
    await page.reload();
    await at('zone:zone_b');
    await id('op-event-detail').waitFor();
    if (await text('op-now') !== told) say('a reload shows another minute');
    const other = await context.newPage();
    watch(other);
    await other.goto(address);
    await other.getByTestId('op-now').waitFor();
    if (await other.getByTestId('op-now').innerText() !== told) say('the shared address shows another minute');
    await other.close();
    step('address');

    // 8. The server goes away and comes back as a new process.
    quiet = true;
    const old = await text('op-at-measured');
    await stop();
    await id('op-lost').waitFor({ timeout: 25000 });
    if (await text('op-at-measured') !== old) say('the old values are gone with the connection');
    if (!/read at .* ago/.test(await text('op-lost'))) say('the old values have no age');
    await page.evaluate(() => document.querySelector('.op').scrollTo(0, 0));
    await shot('lost');
    await start();
    await id('op-back').waitFor({ timeout: 25000 });
    quiet = false;
    const asked = [];
    page.on('request', (r) => asked.push(r.url()));
    await page.waitForTimeout(5500);
    if (asked.some((u) => /series|equipment|steps/.test(u))) say('values were refreshed without a word');
    await shot('back');
    await id('op-load').click();
    await id('op-back').waitFor({ state: 'detached' });
    await page.waitForFunction((v) => document.querySelector('[data-testid=op-at-measured]')?.textContent === v, old).catch(() => say('other values after the restart'));
    step('connection lost, server restarted');

    // 9. A server that asks for a token, and another token in the same page.
    quiet = true;
    await stop();
    await start({ TWIN_API_KEY: key, TWIN_PROTECT_READS: '1' });
    await id('op-refused').waitFor({ timeout: 30000 });
    if (await id('op-facts').count() || await id('op-place').count()) say('values stay although the server refuses');
    await shot('refused');
    const enter = async (value) => {
      if (!(await id('twin-token').isVisible())) await page.locator('.more summary').click();
      await id('twin-token').fill(value);
      return page.evaluate(() => { document.querySelector('.more form button[type=submit]').click(); return new Promise((r) => requestAnimationFrame(() => r(document.querySelectorAll('[data-testid=op-facts], [data-testid=op-place], [data-testid=op-chart], [data-testid=op-event]').length))); });
    };
    await enter(key);
    await at('zone:zone_b');
    await id('op-event').first().waitFor({ timeout: 60000 });
    if (page.url().includes(key) || (await page.evaluate(() => Object.values(localStorage).join())).includes(key)) say('the token is in the address or in lasting storage');
    const left = await enter('another-token');
    if (left) say(`${left} parts read with the old token stay on the page`);
    await id('op-refused').waitFor();
    await stop();
    await start();
    await enter('');
    await at('zone:zone_b');
    quiet = false;
    step('token');

    // 10. First steps, calibration, the other theme, and the focus.
    await id('op-view-steps').click();
    await id('op-next-step').waitFor();
    await shot('first-steps', true);
    await id('op-next-step').click();
    await id('op-calibrate').waitFor();
    if (!(await id('op-bills-text').isVisible())) await id('op-add-bills').click();
    await id('op-bills-title').fill(`Made bills ${size}`);
    await id('op-bills-evidence').fill('Made for this test');
    await id('op-bills-origin').selectOption('synthetic');
    await id('op-bills-kind').selectOption('typical');
    await id('op-bills-text').fill('E1,electricity,06/01/2025,2025-02-04,900,kWh');
    await id('op-bills-save').click();
    await page.getByText('Line 1: write days as 2026-01-31').waitFor();
    await shot('bills');
    const reads = ['2025-01-06', '2025-02-04', '2025-03-07', '2025-04-05', '2025-05-07', '2025-06-05', '2025-07-07', '2025-08-06', '2025-09-05', '2025-10-06', '2025-11-05', '2025-12-05', '2026-01-07', '2026-02-05', '2026-03-06', '2026-04-07', '2026-05-06', '2026-06-05', '2026-07-08'];
    const kwh = [1650, 1500, 1050, 800, 900, 1150, 1300, 1250, 1050, 800, 1000, 1700, 1660, 1480, 1090, 790, 880, 1180];
    await id('op-bills-text').fill(kwh.map((v, i) => `E1,electricity,${reads[i]},${reads[i + 1]},${v + (phone ? 1 : 0)},kWh${i === 4 ? ',estimated' : ''}`).join('\n'));
    await id('op-bills-save').click();
    await id('op-add-plan').waitFor();
    await id('op-holdout').fill('2026-01-07');
    await id('op-steps').selectOption('4');
    await id('op-plan-save').click();
    await id('op-split').waitFor();
    if (!/\d+ bills for fitting, 6 held back/.test(await text('op-split'))) say(`the split is ${await text('op-split')}`);
    if (!/locked/.test(await text('op-parameters'))) say('no parameter is locked with a reason');
    await shot('plan', true);
    if (process.env.FIT && first) {
      await id('op-fit').waitFor({ timeout: 1800000 });
      await shot('plan-done', true);
      if (!/4 steps an hour, the model has \d+/.test(await text('op-steps-check'))) say('the page does not say what the coarser step changes');
      await id('op-fit').click();
      await id('op-make-candidate').waitFor({ timeout: 1800000 });
      await id('op-make-candidate').click();
      await id('op-candidate').waitFor();
      await shot('fit', true);
      if ((await api('/api/model/identity?version=active')).sha256 !== model.sha256) say('the fit changed the active model');
    } else {
      await page.getByRole('button', { name: 'Stop', exact: true }).click().catch(() => undefined);
    }
    step('first steps and bills');
    await id('theme-toggle').click();
    await shot('calibrate-light', true);
    await id('op-view-watch').click();
    await at('zone:zone_b');
    await id('op-event').first().waitFor();
    await shot('light', true);
    await page.evaluate(() => document.querySelector('.op').scrollTo(0, 0));
    await id('op-view-watch').focus();
    for (let i = 0; i < 25; i++) {
      await page.keyboard.press('Tab');
      const bare = await page.evaluate(() => { const e = document.activeElement, s = getComputedStyle(e); return e === document.body || s.outlineStyle === 'none' || !parseFloat(s.outlineWidth) ? `${e.tagName} ${e.textContent.slice(0, 30)}` : ''; });
      if (bare) say(`no visible focus on ${bare}`);
    }
    if (phone && await page.evaluate(() => document.getAnimations().length)) say('something moves although less motion was asked for');
    step('light, keyboard focus');
  } catch (e) {
    say(`stopped after “${passed.at(-1) ?? 'nothing'}”: ${String(e).slice(0, 500)}`);
    await page.screenshot({ path: `${out}/${size}-failed.png` }).catch(() => undefined);
  }
  await context.close();
}

try {
  await start();
  const model = { name: 'two_zone.idf', text: readFileSync(fileURLToPath(new URL('../../examples/two_zone/two_zone.idf', import.meta.url)), 'utf8') };
  const brought = await api('/api/model/imports', { kind: 'fresh', title: 'Two zones', model });
  const candidate = await api(`/api/model/imports/${brought.id}/candidate`, {});
  await api(`/api/model/candidates/${candidate.id}/check`, {});
  await api(`/api/model/candidates/${candidate.id}/publish`, {});
  for (const [name, day] of [['healthy-1', '06'], ['healthy-2', '07'], ['healthy-3', '09']]) await finished(await begin(name, day));
  let first = true;
  for (const size of only === 'both' ? ['desktop', 'phone'] : [only]) {
    await journey(size, first);
    first = false;
    if (!(await alive())) await start();
  }
} catch (e) {
  problems.push(String(e).slice(0, 600));
}
await browser.close();
await stop().catch((e) => problems.push(String(e)));
console.log(problems.length ? problems.join('\n') : 'no problems found');
process.exitCode = problems.length ? 1 : 0;
