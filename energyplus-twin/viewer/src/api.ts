/** The EnergyPlus server as the page asks it. A server with tokens answers 401; the token is kept for this tab only. */
const KEY = 'twin-token';
export class Refused extends Error {}
export const useToken = (token: string) => sessionStorage.setItem(KEY, token.trim());
async function ask(path: string, body?: unknown, method = body === undefined ? 'GET' : 'POST'): Promise<Response> {
  const token = sessionStorage.getItem(KEY);
  const r = await fetch(`..${path}`, { method, headers: { ...(body === undefined ? {} : { 'Content-Type': 'application/json' }), ...(token ? { Authorization: `Bearer ${token}` } : {}) }, body: body === undefined ? undefined : JSON.stringify(body) });
  if (r.status === 401 || r.status === 403) throw new Refused('This server needs a token');
  if (!r.ok) { const said = await r.json().catch(() => ({})); throw new Error(said.detail || said.error || `The server answered ${r.status}`); }
  return r;
}
export const json = async <T>(path: string, body?: unknown): Promise<T> => (await ask(path, body)).json();
export const drop = async (path: string): Promise<void> => { await ask(path, undefined, 'DELETE'); };
export const words = async (path: string) => (await ask(path)).text();
export const file = async (path: string) => (await ask(path)).blob();

export type Season = 'winter' | 'summer';
/** A simulated day. rooms: thermostats that were turned on the page, [heat to, cool to] in °C. */
export async function simulatedDay<T>(season: Season, rooms: Record<string, [number, number]>, onProgress: (pct: number) => void, alive: () => boolean): Promise<T | null> {
  while (alive()) {
    const r = await ask(`/api/pages/day/${season}`, { rooms }), said = await r.json();
    if (r.status === 200) return said as T;
    onProgress(said.progress);
    await new Promise((done) => setTimeout(done, 700));
  }
  return null;
}
