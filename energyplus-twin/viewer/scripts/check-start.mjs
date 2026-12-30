// Starting a simulation when the answers come late, not at all, or while the page is reloaded. Needs a TEST server that nothing else uses.
//   node scripts/check-start.mjs <test server> <file for the timings> [number of one case]
// Every case counts the starts that the page sent and the runs that the server has: one start, one run, and the page never loses it.
import { writeFileSync } from 'node:fs';
import { chromium } from '@playwright/test';

const [base, out, only] = process.argv.slice(2);
if (!out) throw new Error('usage: check-start.mjs <test server> <file for the timings>');
const browser = await chromium.launch({ channel: process.env.BROWSER_CHANNEL || undefined, args: process.env.BROWSER_GPU ? [] : ['--use-angle=swiftshader', '--enable-unsafe-swiftshader'] });
const get = async (p, body) => (await fetch(base + p, body && { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })).json();
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const until = async (what, ms = 15000) => { for (const end = Date.now() + ms; Date.now() < end; await wait(50)) if (await what().catch(() => false)) return true; return false; };
const READ = /\/api\/runs\/[0-9a-f-]{36}$/, START = /\/api\/runs$/, STOP = /\/stop$/;
const lines = [`Simulation starts, ${new Date().toISOString()}. Milliseconds since the click. The runs are simulated.`], problems = [];

let nth = 0;
async function scenario(name, { read, start }, act) {
  if (only && Number(only) !== ++nth) return;
  await get('/api/runs/reset', {});
  await until(async () => !(await get('/api/runs?active=true')).length);
  const page = await (await browser.newContext({ viewport: { width: 1440, height: 1000 } })).newPage();
  let t0 = 0, starts = 0, reads = 0;
  const events = [], mark = (text) => events.push(`${String(Date.now() - t0).padStart(7)}  ${text}`);
  const ok = (is, text) => { mark(`${is ? 'ok     ' : 'PROBLEM'} ${text}`); if (!is) { problems.push(`${name}: ${text}`); throw new Error('ended'); } };
  await page.route(READ, async (route) => {
    const n = ++reads, what = read?.(n);
    if (what === 'fail') { mark(`read ${n} fails`); return route.abort().catch(() => undefined); }
    if (what === 'gone') return route.fulfill({ status: 404, contentType: 'application/json', body: '{"error":"not found","detail":"no such run"}' });
    if (what) { mark(`read ${n} is held for ${what} ms`); await wait(what); }
    await route.continue().catch(() => undefined);
  });
  await page.route(START, async (route) => {
    if (route.request().method() !== 'POST') return route.continue();
    starts++;
    if (!start) return route.continue();
    await route.fetch();
    mark('the server started the run, and its answer is lost');
    return route.abort();
  });
  page.setDefaultTimeout(15000);
  page.on('response', (r) => { if (r.request().method() === 'POST' && START.test(r.url())) mark(`the start is answered, ${r.status()}`); if (STOP.test(r.url())) mark(`the stop is answered, ${r.status()}`); });
  const saved = () => page.evaluate(() => JSON.parse(sessionStorage.getItem('twin_run') || 'null'));
  const id = (x) => page.getByTestId(x);
  const open = async () => { await page.goto(`${base}/viewer/`); await id('tab-live').click(); };
  await open();
  await id('model-line').filter({ hasText: 'Active model' }).waitFor();
  await until(() => id('start').isEnabled());
  t0 = Date.now();
  await id('start').click();
  try {
    await act({ page, id, ok, mark, saved, open, count: () => reads });
    ok(starts === 1, `the page sent ${starts} start`);
  } catch (e) {
    if (e.message !== 'ended') { problems.push(`${name}: ${e.message}`); mark(`PROBLEM ${e.message}`); }
    mark(`the page: Start ${await id('start').isEnabled({ timeout: 100 }).catch(() => false) ? 'can' : 'can not'} be pressed, kept run ${(await saved())?.id ? 'yes' : 'no'}, active on the server ${(await get('/api/runs?active=true')).filter((r) => r.control_owner).length}`);
  }
  const runs = (await get('/api/runs?limit=100')).filter((r) => Date.parse(r.created_at) >= t0 - 1000 && r.control_owner);
  mark(`${runs.length === 1 ? 'ok     ' : 'PROBLEM'} the server has ${runs.length} run of it`);
  if (runs.length !== 1) problems.push(`${name}: ${runs.length} runs`);
  for (const r of runs) for (const k of ['created_at', 'started_at', 'updated_at', 'ended_at']) if (r[k]) events.push(`${String(Date.parse(r[k]) - t0).padStart(7)}  server: ${k.replace('_at', '')}, ${r.status} at step ${r.step_index}`);
  lines.push('', name, ...events.sort((a, b) => parseInt(a) - parseInt(b)));
  await page.context().close();
}
const kept = async ({ ok, saved, id }, text) => {
  ok(await until(async () => Boolean((await saved())?.id), 6000), `the page keeps the run ${text}`);
  ok(await until(async () => (await id('stop').isVisible()) && (await id('stop').isEnabled()), 3000), 'and can stop it');
};
const active = async (c) => c.ok(await until(async () => (await c.id('stop').isVisible()) && c.count() > 0 && !(await c.id('run-pending').isVisible()), 20000), 'the page follows the run');
const ended = async (c) => {
  await c.id('stop').click({ timeout: 5000 }).catch(() => c.ok(false, 'Stop can not be pressed'));
  c.ok(await until(async () => !(await get('/api/runs?active=true')).length), 'the server has stopped it');
  c.ok(await until(async () => (await c.saved()) === null && await c.id('start').isEnabled()), 'after that the page forgets it and can start again');
};

await scenario('The first read takes 8 s', { read: (n) => n === 1 && 8000 }, async (c) => { await kept(c, 'before the first read is answered'); await active(c); await ended(c); });
await scenario('The first two reads fail', { read: (n) => n <= 2 && 'fail' }, async (c) => { await kept(c, 'after a failed read'); await active(c); await ended(c); });
let blocked = true;
await scenario('Reloaded while no read is answered', { read: () => blocked && 'fail' }, async (c) => {
  await kept(c, 'before the reload');
  await c.open();
  c.mark('reloaded');
  await wait(2500);
  await kept(c, 'after the reload and more failed reads');
  c.ok(!(await c.id('start').isVisible()), 'and offers no second start');
  blocked = false;
  await active(c);
  await ended(c);
});
let silent = true;
await scenario('Stopped before any read is answered', { read: () => silent && 'fail' }, async (c) => {
  await kept(c, 'before it is stopped');
  await c.id('stop').click({ timeout: 5000 }).catch(() => c.ok(false, 'Stop can not be pressed'));
  c.ok(await until(async () => !(await get('/api/runs?active=true')).length), 'the server has stopped it');
  c.ok(Boolean((await c.saved())?.id), 'the page keeps it until it has read that');
  silent = false;
  c.ok(await until(async () => (await c.saved()) === null && await c.id('start').isEnabled()), 'after that the page forgets it and can start again');
});
await scenario('The server knows no such run', { read: () => 'gone' }, async (c) => {
  c.ok(await until(async () => (await c.saved()) === null && await c.id('start').isEnabled()), 'the page forgets it and can start again');
});
await scenario('The answer to the start is lost', { start: 'lost' }, async (c) => {
  c.ok(await until(() => c.id('run-found').isVisible(), 40000), 'the page finds the run on the server');
  c.ok(!(await c.id('start').isVisible()) || !(await c.id('start').isEnabled()), 'and offers no second start before that');
  await c.id('run-found').click({ timeout: 3000 }).catch(() => c.ok(false, 'it can not be taken over'));
  await active(c);
  await ended(c);
});
const load = [];
const busy = async () => { for (let i = 0; i < 3; i++) load.push(await get('/api/runs', { clock_mode: 'batch', duration_s: 86400 * 30, config: { start_at: '01-15' } })); };
await scenario('Beside three simulations and 200 requests in a row', {}, async (c) => {
  await busy();
  const asks = Promise.all(Array.from({ length: 8 }, async () => { for (let i = 0; i < 25; i++) await get('/api/model/geometry').catch(() => undefined); }));
  await kept(c, 'under load');
  await active(c);
  await asks;
  c.mark(`the other simulations are at step ${(await Promise.all(load.map((r) => get(`/api/runs/${r.run_id}`)))).map((r) => r.step_index).join(', ')}`);
  await get(`/api/runs/reset`, {}).then(() => undefined);
  c.ok(await until(async () => (await c.saved()) === null), 'a stop by somebody else is seen');
});
await browser.close();
lines.push('', problems.length ? `${problems.length} problems` : 'no problem');
writeFileSync(out, lines.join('\n') + '\n');
console.log(lines.join('\n'));
process.exit(problems.length ? 1 : 0);
