/** Everything the wiring check and the status panel read on the device. A request that is not a GET is refused here, before it leaves the page. */
import { allPoints, pickPoint } from './binding';
import type { RelayRead } from './edgeCore';
import { nfNow } from './nfApi';
import type { EdgeStatus, Evidence, RelayEvidence } from './ops';
import { type BacnetValue, COMMAND_NAME, resolveRelay, type Role, scalar, slotValue } from './relay';
import type { PointBinding } from './twinConfig';

export type Get = (url: string) => Promise<Response>;
/** The one way out for diagnostics. */
export const readOnly = (send: (url: string, init?: RequestInit) => Promise<Response> = (u, i) => fetch(u, i)): Get & ((url: string, init?: RequestInit) => Promise<Response>) => (url: string, init?: RequestInit) => {
  if ((init?.method ?? 'GET').toUpperCase() !== 'GET' || init?.body) throw new Error('A check may only read');
  return send(url, { ...init, method: 'GET', cache: 'no-store', signal: init?.signal ?? AbortSignal.timeout(10000) });
};

export const STATUS_KEY = 'energyplus-twin/edge/status';
const json = async (r: Response, what: string) => { if (!r.ok) throw new Error(`${what}: HTTP ${r.status}`); return r.json(); };

async function readKept(get: Get, key: string, what: string) {
  const body = await json(await get(`/api/v1/point/configkeys?keys=${encodeURIComponent(key)}`), what), raw = body.values?.[key];
  return raw ? JSON.parse(new TextDecoder().decode(Uint8Array.from(atob(raw), (c) => c.charCodeAt(0)))) : null;
}
/** The setpoints that somebody asked the thermostat to hold, with the id of that order. Null when nobody ever did. */
export const readHold = (get: Get): Promise<{ id?: string } | null> => readKept(get, 'energyplus-twin/edge/hold', 'stored hold');

/** The last minute of the edge service, as it stored it. Null when there is none. The service itself is not called. */
export async function readEdge(get: Get): Promise<EdgeStatus | null> {
  const doc = await readKept(get, STATUS_KEY, 'stored status');
  if (!doc) return null;
  if (doc?.format !== 'edge-status/v1') throw new Error(`the edge service stores ${doc?.format ?? 'an unknown format'}, and this page reads edge-status/v1`);
  return doc;
}

/** Who holds the outputs. Names of other commands are not looked at. */
export async function readOwner(get: Get): Promise<NonNullable<Evidence['owner']>> {
  const body = await json(await get('/api/v2/command'), 'command list');
  const hit = (body.commands ?? []).find((c: { name?: string }) => c.name === COMMAND_NAME);
  const until = Date.parse(hit?.expires_at ?? hit?.expiresAt ?? '');
  return hit ? { held: true, id: String(hit.id), ...(Number.isFinite(until) ? { until } : {}) } : { held: false };
}

export async function readRelay(query: string, get: Get): Promise<RelayRead> {
  const property = async (id: string): Promise<BacnetValue & { array?: BacnetValue[] }> => {
    const body = await json(await get(`/api/v1/bacnet/readproperty?${query}&property_id=${id}`), 'BACnet read');
    if (!body.value) throw new Error('BACnet read: no value');
    return body.value;
  };
  try {
    const array = ((await property('PROP_PRIORITY_ARRAY')).array ?? []).map(slotValue);
    const present = scalar(await property('PROP_PRESENT_VALUE'));
    return { array, present, at: nfNow() };
  } catch (e) {
    return { problem: (e as Error).message, code: 'communication' };
  }
}

export type Found = Pick<Evidence, 'edge' | 'edgeError' | 'owner' | 'relays'>;
/** One pass over the whole path. Every part fails on its own, so that one gap does not hide the others. */
export async function readPath(bindings: PointBinding[], get: Get): Promise<Found> {
  const out: Found = { edge: null, edgeError: '', owner: null, relays: {} };
  const list = await allPoints('default', get).catch((e: Error) => e);
  for (const [role, id] of [['heat', 'heat_call'], ['cool', 'cool_call']] as [Role, string][]) {
    const b = bindings.find((x) => x.id === id);
    if (!b) continue;
    const at: RelayEvidence = { wanted: b.real_point, pin: b.pin, point: null, problem: '', code: '', read: null };
    out.relays[role] = at;
    if (list instanceof Error) { Object.assign(at, { problem: list.message, code: 'communication' }); continue; }
    try {
      at.point = pickPoint(list, b.real_point);
      at.read = await readRelay(resolveRelay([at.point], at.point.uuid).query, get);
    } catch (e) {
      const code = (e as { code?: string }).code;
      Object.assign(at, at.point ? { point: null, problem: (e as Error).message, code: 'point_type' } : { problem: (e as Error).message, code });
    }
  }
  out.owner = await readOwner(get).catch(() => null);
  out.edge = await readEdge(get).catch((e: Error) => { out.edgeError = e.message; return null; });
  return out;
}
