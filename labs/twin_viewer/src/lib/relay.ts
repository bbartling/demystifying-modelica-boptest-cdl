/**
 * Optional bench relay output that follows the CDL heating or cooling call (Normal Framework only).
 *
 * Safe by default:
 *   - nothing is written until the user arms the relays, and arming is never remembered;
 *   - an output that anybody already commands (any occupied priority slot) is refused and left alone;
 *   - every write lives in a Normal Framework command with a short lease. If the page closes or the network
 *     drops, Normal Framework releases the output itself when the lease ends;
 *   - off means "release our slot", never "write 0", so the controller's own logic takes over again.
 */
import { nfNow } from './nfApi';

export type Role = 'heat' | 'cool';
export type Calls = Record<Role, boolean>;
export type RelayPoint = { uuid: string; name: string; label: string; query: string };
export type RelayView = {
  role: Role;
  name: string;
  label: string;
  /** Read back from the device, not assumed from the write. */
  on: boolean | null;
  /** BACnet priority slot (1-16) that holds the output, or null when it is not commanded. */
  slot: number | null;
  leased: boolean;
  /** What the last command came to: confirmed only after the device reads back what was asked. */
  phase: 'idle' | 'pending' | 'confirmed' | 'error';
  /** When the device was last read. */
  readAt: number | null;
};
export type RelayState = { armed: boolean; relays: RelayView[]; message: string; error: boolean };

export const LEASE_S = 120;
const RENEW_BELOW_S = 80;
const REREAD_MS = 15000;
const READ_TRIES = 3;
const SETTLE_READS = 10;
const SETTLE_MS = 700;
const LAYER = 'default';

type NfPoint = {
  uuid: string;
  name: string;
  protocolId?: string;
  attrs?: Record<string, string>;
  hpldata?: { deviceAddress?: { mac?: string; net?: number; adr?: string; portId?: number } };
};
type BacnetValue = { null?: boolean; enumerated?: number; real?: number; unsigned?: number; boolean?: boolean };
export type Fetch = (url: string, init?: RequestInit) => Promise<Response>;

/** ?heatRelay=...&coolRelay=... — point name, BACnet object (bo.12) or UUID. No default: without it there is no relay. */
export function relayConfig(search: string): Partial<Record<Role, string>> {
  const q = new URLSearchParams(search);
  const out: Partial<Record<Role, string>> = {};
  const heat = q.get('heatRelay')?.trim();
  const cool = q.get('coolRelay')?.trim();
  if (heat) out.heat = heat;
  if (cool) out.cool = cool;
  return out;
}

/** The calls the relays may follow. Only a running, fresh, CDL-mode session counts; anything else means off. */
export function gateCalls(s: { status: string; cdlMode: boolean; callHeat: boolean | null; callCool: boolean | null }): Calls {
  const live = s.status === 'running' && s.cdlMode;
  const heat = live && s.callHeat === true;
  const cool = live && s.callCool === true;
  return heat && cool ? { heat: false, cool: false } : { heat, cool };
}

/** Exactly one BACnet binary output may match; anything else is refused. */
export function resolveRelay(points: NfPoint[], wanted: string): RelayPoint {
  const hits = points.filter((p) => p.uuid === wanted || p.name === wanted || p.protocolId === wanted);
  if (hits.length !== 1) throw new Error(`${hits.length} points match "${wanted}"; expected one`);
  const p = hits[0];
  const object = /^bo\.(\d+)$/.exec(p.protocolId || '');
  if (!object) throw new Error(`${p.name} is not a BACnet binary output`);
  const a = p.hpldata?.deviceAddress;
  if (!a?.mac) throw new Error(`${p.name} has no BACnet address, so it cannot be read back`);
  const q = new URLSearchParams({
    'object_id.object_type': 'OBJECT_BINARY_OUTPUT',
    'object_id.instance': object[1],
    array_index: '4294967295',
    'device_address.mac': a.mac,
    'device_address.port_id': String(a.portId ?? 1),
  });
  if (a.net) q.set('device_address.net', String(a.net));
  if (a.adr) q.set('device_address.adr', a.adr);
  return { uuid: p.uuid, name: p.name, label: p.attrs?.prop_description || '', query: q.toString() };
}

const scalar = (v: BacnetValue): number | null => {
  const x = v.enumerated ?? v.unsigned ?? v.real ?? (v.boolean === undefined ? undefined : Number(v.boolean));
  return x === undefined ? null : Number(x);
};

/** Highest-priority occupied slot of a BACnet priority array. */
export function activeSlot(array: BacnetValue[]): { slot: number; value: number | null } | null {
  const i = array.findIndex((v) => !v.null);
  return i < 0 ? null : { slot: i + 1, value: scalar(array[i]) };
}

type Item = Pick<RelayView, 'role' | 'on' | 'slot' | 'phase' | 'readAt'> & { point: RelayPoint; commandId: string | null; expires: number };

export class RelayController {
  private items: Item[] = [];
  private armed = false;
  private message = '';
  private error = false;
  private chain: Promise<unknown> = Promise.resolve();
  private calls: Calls = { heat: false, cool: false };
  private syncQueued = false;
  private lastRead = 0;
  private readonly wanted: Partial<Record<Role, string>>;
  private readonly onChange: (s: RelayState) => void;
  private readonly fetcher: Fetch;
  private readonly pause: (ms: number) => Promise<unknown>;

  constructor(
    wanted: Partial<Record<Role, string>>,
    onChange: (s: RelayState) => void,
    fetcher: Fetch = (u, i) => fetch(u, i),
    pause = (ms: number): Promise<unknown> => new Promise((r) => setTimeout(r, ms)),
  ) {
    this.pause = pause;
    this.wanted = wanted;
    this.onChange = onChange;
    this.fetcher = fetcher;
  }

  state(): RelayState {
    return {
      armed: this.armed,
      message: this.message,
      error: this.error,
      relays: this.items.map((i) => ({
        role: i.role, name: i.point.name, label: i.point.label, on: i.on, slot: i.slot, leased: i.commandId !== null, phase: i.phase, readAt: i.readAt,
      })),
    };
  }

  /** One operation at a time, so a slow write can never land after a release. */
  private run(job: () => Promise<void>): Promise<void> {
    const next = this.chain.then(job).catch((e) => this.say(String(e instanceof Error ? e.message : e), true)).then(() => this.onChange(this.state()));
    this.chain = next;
    return next;
  }

  private say(message: string, error = false): void {
    this.message = message;
    this.error = error;
  }

  private async call(method: string, path: string, body?: unknown): Promise<Response> {
    return this.fetcher(path, {
      method,
      cache: 'no-store',
      headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: AbortSignal.timeout(path.includes('/readproperty') ? 8000 : 20000),
    });
  }

  private async property(point: RelayPoint, property: string): Promise<BacnetValue & { array?: BacnetValue[] }> {
    // A busy MS/TP trunk loses a read now and then. That is no reason to drop a relay; three in a row are.
    let why = '';
    for (let i = 0; i < READ_TRIES; i++) {
      if (i) await this.pause(SETTLE_MS);
      try {
        const r = await this.call('GET', `/api/v1/bacnet/readproperty?${point.query}&property_id=${property}`);
        const body = r.ok ? await r.json() : null;
        if (body?.value) return body.value;
        why = r.ok ? 'no value' : `HTTP ${r.status}`;
      } catch (e) {
        why = String(e instanceof Error ? e.message : e);
      }
    }
    throw new Error(`${point.name}: read failed ${READ_TRIES} times (${why})`);
  }

  private async readBack(item: Item): Promise<void> {
    this.lastRead = nfNow();
    item.on = null;
    item.slot = null;
    const array = (await this.property(item.point, 'PROP_PRIORITY_ARRAY')).array || [];
    if (array.length !== 16) throw new Error(`${item.point.name}: no priority array`);
    const present = scalar(await this.property(item.point, 'PROP_PRESENT_VALUE'));
    item.slot = activeSlot(array)?.slot ?? null;
    item.on = present === null ? null : present === 1;
    item.readAt = nfNow();
  }

  /** Show a command as pending while it runs, then as confirmed by the read-back or as failed. */
  private async tracked(item: Item, job: () => Promise<void>): Promise<void> {
    item.phase = 'pending';
    this.onChange(this.state());
    try {
      await job();
      item.phase = 'confirmed';
    } catch (e) {
      item.phase = 'error';
      throw e;
    }
  }

  /** Normal Framework answers before the device has taken a write or a release, so read until it shows. */
  private async settle(item: Item, done: () => boolean): Promise<boolean> {
    for (let i = 0; i < SETTLE_READS; i++) {
      if (i) await this.pause(SETTLE_MS);
      await this.readBack(item);
      if (done()) return true;
    }
    return false;
  }

  /** Find the outputs and show their present state. Reads only. */
  load(): Promise<void> {
    return this.run(async () => {
      const r = await this.call('GET', `/api/v1/point/points?page_size=500&layer=${LAYER}`);
      if (!r.ok) throw new Error(`points HTTP ${r.status}`);
      const points = ((await r.json()).points || []) as NfPoint[];
      const items = (['heat', 'cool'] as Role[])
        .filter((role) => this.wanted[role])
        .map((role): Item => ({ role, point: resolveRelay(points, this.wanted[role]!), commandId: null, expires: 0, on: null, slot: null, phase: 'idle', readAt: null }));
      if (new Set(items.map((i) => i.point.uuid)).size !== items.length) throw new Error('heat and cool need two different relays');
      this.items = items;
      for (const i of items) await this.readBack(i);
    });
  }

  arm(): Promise<void> {
    return this.run(async () => {
      if (this.armed) return;
      if (!this.items.length) throw new Error('no relay found');
      for (const i of this.items) {
        await this.readBack(i);
        if (i.slot !== null) throw new Error(`${i.point.name} is already commanded at priority ${i.slot}; not armed`);
      }
      this.armed = true;
      this.say('Armed. The relays follow the CDL call.');
    });
  }

  /** Bring every armed output in line with the calls and keep the leases of the active ones alive. */
  sync(calls: Calls): Promise<void> {
    this.calls = calls;
    if (this.syncQueued) return Promise.resolve(); // the waiting one will use the newest calls
    this.syncQueued = true;
    return this.run(async () => {
      this.syncQueued = false;
      const now = this.calls;
      if (!this.armed) {
        for (const i of this.items) if (i.commandId) await this.tracked(i, () => this.drop(i)); // a release that failed earlier
        return;
      }
      try {
        for (const i of this.items) if (!now[i.role] && i.commandId) await this.tracked(i, () => this.drop(i)); // break before make
        for (const i of this.items) if (now[i.role]) await (i.commandId ? this.renew(i) : this.tracked(i, () => this.energize(i)));
        if (this.armed && nfNow() - this.lastRead > REREAD_MS) for (const i of this.items) await this.readBack(i);
      } catch (e) {
        await this.dropAll();
        throw new Error(`${e instanceof Error ? e.message : e}. Relays released and disarmed.`);
      }
    });
  }

  release(reason = 'Relays released and disarmed.'): Promise<void> {
    this.armed = false; // at once, so that queued syncs only release
    return this.run(async () => {
      await this.dropAll();
      this.say(reason);
    });
  }

  /** Page is going away: best effort. The lease covers the case where this request is lost. */
  abandon(): void {
    this.armed = false;
    for (const i of this.items) {
      if (i.commandId) void this.fetcher(`/api/v2/command/${i.commandId}`, { method: 'DELETE', keepalive: true }).catch(() => undefined);
    }
  }

  private async energize(item: Item): Promise<void> {
    await this.readBack(item);
    if (item.slot !== null) throw new Error(`${item.point.name} is already commanded at priority ${item.slot}`);
    if (!this.armed) return; // released while the read was under way
    // The name is a lock: Normal Framework answers 409 when another page already drives this relay.
    const start = await this.call('POST', '/api/v2/command', { name: `boptest-twin-${item.role}-relay`, duration: `${LEASE_S}s` });
    if (start.status === 409) throw new Error(`another page drives the ${item.role} relay (lease up to ${LEASE_S} s)`);
    if (!start.ok) throw new Error(`command start HTTP ${start.status}`);
    item.commandId = String((await start.json()).id);
    item.expires = nfNow() + LEASE_S * 1000;
    const write = await this.call('POST', '/api/v2/command/write', {
      command_id: item.commandId,
      cancel_on_conflict: true,
      writes: [{ point: { uuid: item.point.uuid, layer: LAYER }, value: { real: 1 } }],
    });
    const reply = write.ok ? await write.json() : null;
    if (!reply || reply.errors?.length || !reply.writes?.length) {
      throw new Error(`${item.point.name}: write failed (${reply?.errors?.[0]?.error?.message || `HTTP ${write.status}`})`);
    }
    if (!(await this.settle(item, () => item.on === true && item.slot !== null))) throw new Error(`${item.point.name}: write accepted, but the output does not read back active`);
    this.say(`${item.role === 'heat' ? 'Heating' : 'Cooling'} call: ${item.point.name} energized.`);
  }

  private async renew(item: Item): Promise<void> {
    if (item.expires - nfNow() > RENEW_BELOW_S * 1000) return;
    const until = nfNow() + LEASE_S * 1000;
    const r = await this.call('POST', `/api/v2/command/${item.commandId}`, { new_expiration: new Date(until).toISOString() });
    if (!r.ok) throw new Error(`${item.point.name}: lease not renewed (HTTP ${r.status})`);
    item.expires = until;
    await this.readBack(item);
  }

  private async drop(item: Item): Promise<void> {
    const r = await this.call('DELETE', `/api/v2/command/${item.commandId}`);
    if (!r.ok && r.status !== 404) throw new Error(`${item.point.name}: release failed (HTTP ${r.status}); the lease ends within ${LEASE_S} s`);
    item.commandId = null; // 404: the lease already ended
    if (!(await this.settle(item, () => item.slot === null))) throw new Error(`${item.point.name} is still held at priority ${item.slot}`);
    this.say(`${item.point.name} released.`);
  }

  private async dropAll(): Promise<void> {
    this.armed = false;
    const failed: string[] = [];
    for (const i of this.items) {
      if (i.commandId) await this.tracked(i, () => this.drop(i)).catch((e) => failed.push(String(e instanceof Error ? e.message : e)));
    }
    if (failed.length) throw new Error(failed.join('; '));
  }
}
