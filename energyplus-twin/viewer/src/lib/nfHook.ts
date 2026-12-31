/** Minimal port of twin_bar.js hook runner (Normal Framework drops returnValue; answers live in run events). */

const LEGACY_APP = 'boptest-twin';
function nfAppId(): string {
  if (typeof window === 'undefined') return 'energyplus-twin';
  return window.location.pathname.includes(LEGACY_APP) ? LEGACY_APP : 'energyplus-twin';
}
const hookBase = () => `/api/v1/apps/${nfAppId()}/hooks/`;
const ACTIVE = ['STATE_ENQUEUED', 'STATE_SCHEDULED', 'STATE_RUNNING', 'STATE_UNSPECIFIED', 'STATE_UNKNOWN'];

function parseJson(x: unknown): unknown {
  if (typeof x !== 'string') return x;
  try {
    return JSON.parse(x);
  } catch {
    return x;
  }
}

function answerOf(run: { results?: unknown; result?: unknown; error?: unknown; message?: unknown }): unknown {
  const results = run.results;
  const map = results && typeof results === 'object' ? Object.values(results as object) : [];
  const groups = map.filter((g) => g && typeof g === 'object' && ('events' in g || 'returnValue' in g));
  const parts = groups
    .flatMap((g) => (g as { events?: { message?: string }[] }).events || [])
    .map((e) => parseJson(e && e.message))
    .filter((p) => p && typeof p === 'object' && 'twin_answer' in (p as object));
  if (parts.length && new Set(parts.map((p) => (p as { part: number }).part)).size === (parts[0] as { parts: number }).parts) {
    return parseJson(
      parts
        .sort((a, b) => (a as { part: number }).part - (b as { part: number }).part)
        .map((p) => (p as { data: string }).data)
        .join(''),
    );
  }
  const said = groups
    .map((g) => (g as { returnValue?: string; error?: { message?: string } }).returnValue || (g as { error?: { message?: string } }).error?.message)
    .find(Boolean);
  return parseJson(said || run.result || run.error || run.message || null);
}

async function findRun(hook: string, pid: string, requestId: string, results = false): Promise<unknown> {
  for (let page = 0; page < 8; page++) {
    const r = await fetch(
      `${hook}/runs?${results ? 'include_results=true&include_logs=true&' : ''}page_size=5&page_offset=${page * 5}`,
      { cache: 'no-store' },
    );
    if (!r.ok) return null;
    const body = await r.json();
    const runs = body.runs || [];
    const hit = runs.find(
      (run: { pid: string; args?: unknown }) =>
        (pid ? String(run.pid) === pid : JSON.stringify([run.args, (run as { results?: unknown }).results]).includes(requestId)),
    );
    if (hit) return hit;
    if (runs.length < 5) return null;
  }
  return null;
}

export async function runHookOnce(
  args: Record<string, string | boolean | number>,
  onQueued?: () => void,
  hookId = 'eplus-twin',
): Promise<{ ok: boolean; result?: unknown; error?: string; unanswered?: boolean }> {
  const hook = hookBase() + hookId;
  // randomUUID exists only on HTTPS and localhost; a Normal Framework box on the LAN is plain HTTP.
  const requestId = crypto.randomUUID?.() ?? `${Date.now()}-${Math.random().toString(36).slice(2)}`;
  const text = Object.fromEntries(Object.entries({ ...args, request_id: requestId }).map(([k, v]) => [k, String(v)]));
  let pid = '';
  try {
    const tr = await fetch(hook, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(text),
    });
    if (tr.status >= 400 && tr.status < 500) return { ok: false, error: 'refused' };
    if (!tr.ok) return { ok: false, error: `HTTP ${tr.status}`, unanswered: true };
    const trigger = await tr.json();
    pid = String(trigger.pid || '');
  } catch (e) {
    return { ok: false, error: String(e), unanswered: true };
  }
  let late = 0;
  const until = Date.now() + (args.action === 'start' ? 240_000 : 120_000);
  while (Date.now() < until) {
    await new Promise((res) => setTimeout(res, 700));
    const seen = (await findRun(hook, pid, requestId)) as { state?: string } | null;
    if (seen?.state === 'STATE_ENQUEUED') onQueued?.();
    if (!seen?.state || ACTIVE.includes(seen.state)) continue;
    const run = (await findRun(hook, pid, requestId, true)) as { state?: string } | null;
    const result = run && answerOf(run as Parameters<typeof answerOf>[0]);
    if (!result && ++late < 5) continue;
    return { ok: seen.state === 'STATE_SUCCESS', result };
  }
  return { ok: false, error: 'timeout', unanswered: true };
}