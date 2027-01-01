/** One order to a hook of Normal Framework. It drops what a hook returns, so the answer is in the events of the run. */

interface Run { pid: string; state?: string; args?: unknown; results?: Record<string, { events?: { message?: string }[]; error?: { message?: string } }> }
const APP = '/api/v1/apps/energyplus-twin/hooks/', DONE = ['STATE_SUCCESS', 'STATE_ERROR', 'STATE_FAILED', 'STATE_CANCELLED'];
const wait = (ms: number) => new Promise((done) => setTimeout(done, ms));

export async function askHook(hook: string, args: Record<string, string | number>): Promise<void> {
  const text = Object.fromEntries(Object.entries(args).map(([k, v]) => [k, String(v)]));
  const asked = await fetch(APP + hook, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(text), signal: AbortSignal.timeout(15000) });
  if (!asked.ok) throw new Error(`Normal Framework answered ${asked.status}`);
  const pid = String((await asked.json()).pid ?? '');
  for (const until = Date.now() + 90000; Date.now() < until; await wait(700)) {
    const r = await fetch(`${APP}${hook}/runs?include_results=true&page_size=10`, { cache: 'no-store' });
    const run = r.ok ? ((await r.json()).runs as Run[] | undefined)?.find((x) => String(x.pid) === pid) : undefined;
    if (!run?.state || !DONE.includes(run.state)) continue;
    if (run.state === 'STATE_SUCCESS') return;
    throw new Error(Object.values(run.results ?? {}).map((x) => x.error?.message).find(Boolean) ?? 'not taken');
  }
  throw new Error('no answer');
}
