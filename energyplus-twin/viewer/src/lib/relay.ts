/**
 * Optional bench relay output that follows the CDL heating or cooling call (Normal Framework only).
 *
 * Safe by default:
 *   - nothing is written until the user arms the relays, and arming is never remembered;
 *   - only a reviewed output can be armed: the bindings file has to name its UUID, object and device;
 *   - page, second page and edge service use one command name, so only one of them can hold the outputs;
 *   - an output that anybody already commands (any occupied priority slot) is refused and left alone;
 *   - every write lives in a Normal Framework command with a short lease. If the page closes or the network
 *     drops, Normal Framework releases the output itself when the lease ends;
 *   - off means "release our slot", never "write 0", so the controller's own logic takes over again.
 */
import { allPoints, type DevicePoint, deviceOf, deviceText, type Pin, pinProblem, pickPoint } from './binding';
import { nfNow } from './nfApi';

export type Role = 'heat' | 'cool';
export type Calls = Record<Role, boolean>;
export type RelayPoint = { uuid: string; name: string; label: string; query: string; object: string; device: string; point: DevicePoint };
export type Wanted = { point: string; pin?: Pin };
export type RelayView = {
  role: Role;
  name: string;
  label: string;
  object: string;
  device: string;
  point: DevicePoint;
  /** The 16 slots of the last read. */
  array: Slot[] | null;
  /** What the last read showed of the slot that we use, whichever slot wins. Null while nothing was read. */
  own: 'empty' | 'held' | 'unreadable' | null;
  /** '' when this is the reviewed output on the reviewed device, else why it can not be armed. */
  review: string;
  /** Read back from the device, not assumed from the write. */
  on: boolean | null;
  /** BACnet priority slot (1-16) that wins, or null when none is in use. It says nothing about the slots behind it. */
  slot: number | null;
  leased: boolean;
  /** What the last command came to: confirmed only after the device reads back what was asked. */
  phase: 'idle' | 'pending' | 'confirmed' | 'error';
  /** When this page last switched it, on the clock of the device. Null while it never did. */
  changedAt?: number | null;
  /** When the device was last read. */
  readAt: number | null;
  /** The platform releases the output at this time (ms), whether or not this page can reach it. */
  until?: number;
};
/** What is known after a release was asked for. Only `confirmed` means: our commands have ended and the device showed our slot empty, whoever else commands the output. */
export type Release = '' | 'pending' | 'confirmed' | 'unknown';
export type RelayState = { armed: boolean; release: Release; relays: RelayView[]; message: string; error: boolean; /** Outputs that were asked for and not found, or found more than once. */ problems?: Partial<Record<Role, { code: string; text: string }>> };

export const LEASE_S = 120;
export const COMMAND_NAME = 'eplus-twin-output'; // the same in edge/nf_ports.js
export const OWN_SLOT = 12; // Normal Framework writes here unless it is told otherwise
const RENEW_BELOW_S = 80;
const REREAD_MS = 15000;
const IDLE_REREAD_MS = 60000; // disarmed: only so that the page does not show an old state
const READ_TRIES = 3;
const SETTLE_READS = 10;
const SETTLE_MS = 700;
const LAYER = 'default';

export type BacnetValue = { null?: boolean; enumerated?: number; real?: number; unsigned?: number; boolean?: boolean };
export type Fetch = (url: string, init?: RequestInit) => Promise<Response>;

/** ?heatRelay=...&coolRelay=... — point name, BACnet object (bo.12) or UUID. No default: without it there is no relay. */
export function relayConfig(search: string): Partial<Record<Role, Wanted>> {
  const q = new URLSearchParams(search);
  const out: Partial<Record<Role, Wanted>> = {};
  const heat = q.get('heatRelay')?.trim();
  const cool = q.get('coolRelay')?.trim();
  if (heat) out.heat = { point: heat };
  if (cool) out.cool = { point: cool };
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
export function resolveRelay(points: DevicePoint[], wanted: string): RelayPoint {
  const p = pickPoint(points, wanted);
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
  return { uuid: p.uuid, name: p.name, label: p.attrs?.prop_description || '', query: q.toString(), object: p.protocolId!, device: deviceText(deviceOf(p)), point: p };
}

export const scalar = (v: BacnetValue): number | null => {
  const x = v.enumerated ?? v.unsigned ?? v.real ?? (v.boolean === undefined ? undefined : Number(v.boolean));
  return x === undefined ? null : Number(x);
};

/** One slot: null only when the device says that it is empty. What can not be read is not empty. The same rule is in edge/nf_ports.js. */
export type Slot = number | null | 'unreadable';
export const slotValue = (v: BacnetValue | null | undefined): Slot => {
  if (!v || typeof v !== 'object') return 'unreadable';
  if (v.null === true) return null;
  const x = scalar(v);
  return x === null || !Number.isFinite(x) ? 'unreadable' : x;
};

/** Highest-priority occupied slot of a BACnet priority array. */
export function activeSlot(array: BacnetValue[]): { slot: number; value: number | null } | null {
  const i = array.findIndex((v) => !v.null);
  return i < 0 ? null : { slot: i + 1, value: scalar(array[i]) };
}

type Item = Pick<RelayView, 'role' | 'on' | 'slot' | 'phase' | 'readAt' | 'review' | 'array' | 'own' | 'changedAt'> & { point: RelayPoint; commandId: string | null; expires: number; /** A release was asked for and nobody saw it yet. */ unseen: boolean };

/** Whether the lease of this page can still hold the output. After its end the platform has released it, even when nobody could be asked. */
export const holds = (r: Pick<RelayView, 'leased' | 'until'>, at = nfNow()): boolean => r.leased && (r.until === undefined || at < r.until);

export class RelayController {
  private items: Item[] = [];
  private armed = false;
  private release_: Release = '';
  private problems: NonNullable<RelayState['problems']> = {};
  private message = '';
  private error = false;
  private chain: Promise<unknown> = Promise.resolve();
  private calls: Calls = { heat: false, cool: false };
  private syncQueued = false;
  private lastRead = 0;
  private readonly wanted: Partial<Record<Role, Wanted>>;
  private readonly onChange: (s: RelayState) => void;
  private readonly fetcher: Fetch;
  private readonly pause: (ms: number) => Promise<unknown>;

  constructor(
    wanted: Partial<Record<Role, Wanted>>,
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
      release: this.release_,
      message: this.message,
      error: this.error,
      problems: this.problems,
      relays: this.items.map((i) => ({
        role: i.role, name: i.point.name, label: i.point.label, object: i.point.object, device: i.point.device, point: i.point.point, array: i.array, own: i.own, review: i.review, on: i.on, slot: i.slot, leased: i.commandId !== null, until: i.expires, phase: i.phase, changedAt: i.changedAt, readAt: i.readAt,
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
    item.readAt = null; // the time of the last good read, so not of one that fails now
    item.on = null;
    item.slot = null;
    item.array = null;
    item.own = null;
    const array = (await this.property(item.point, 'PROP_PRIORITY_ARRAY')).array || [];
    if (array.length !== 16) throw new Error(`${item.point.name}: no priority array`);
    const present = scalar(await this.property(item.point, 'PROP_PRESENT_VALUE'));
    item.array = array.map(slotValue);
    const mine = item.array[OWN_SLOT - 1];
    item.own = mine === null ? 'empty' : mine === 'unreadable' ? mine : 'held';
    const first = item.array.findIndex((v) => v !== null);
    item.slot = first < 0 ? null : first + 1;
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
      const points = await allPoints(LAYER, this.fetcher);
      this.problems = {};
      const found: { role: Role; point: RelayPoint }[] = [];
      for (const role of ['heat', 'cool'] as Role[]) {
        if (!this.wanted[role]) continue;
        try {
          found.push({ role, point: resolveRelay(points, this.wanted[role]!.point) });
        } catch (e) {
          this.problems[role] = { code: (e as { code?: string }).code ?? 'point_type', text: (e as Error).message };
        }
      }
      const items = found.map(({ role, point }): Item => ({ role, point, review: pinProblem(point.point, this.wanted[role]!.pin), commandId: null, expires: 0, unseen: false, on: null, slot: null, array: null, own: null, phase: 'idle', readAt: null, changedAt: null }));
      if (new Set(items.map((i) => i.point.uuid)).size !== items.length) throw new Error('heat and cool need two different relays');
      this.items = items;
      for (const i of items) await this.readBack(i);
      const lost = Object.values(this.problems)[0];
      if (lost) throw new Error(lost.text);
    });
  }

  arm(): Promise<void> {
    return this.run(async () => {
      if (this.armed) return;
      const lost = Object.values(this.problems)[0];
      if (lost || !this.items.length) throw new Error(`${lost?.text ?? 'no relay found'}. Not armed`);
      for (const i of this.items) if (i.review) throw new Error(`${i.point.name} is not approved: ${i.review}. Not armed`);
      for (const i of this.items) {
        await this.readBack(i);
        if (i.slot !== null) throw new Error(`${i.point.name} is already commanded at priority ${i.slot}; not armed`);
      }
      this.armed = true;
      this.release_ = '';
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
        if (this.items.some((i) => i.commandId || i.unseen)) await this.dropAll(); // a release that failed earlier
        if (nfNow() - this.lastRead > IDLE_REREAD_MS) for (const i of this.items) await this.readBack(i);
        return;
      }
      try {
        for (const i of this.items) if (!now[i.role] && i.commandId) await this.tracked(i, () => this.drop(i)); // break before make
        for (const i of this.items) if (now[i.role]) await (i.commandId ? this.renew(i) : this.tracked(i, () => this.energize(i)));
        if (this.armed && nfNow() - this.lastRead > REREAD_MS) for (const i of this.items) { await this.readBack(i); this.stillOurs(i); }
      } catch (e) {
        await this.dropAll();
        throw new Error(`${e instanceof Error ? e.message : e}. Relays released and disarmed.`);
      }
    });
  }

  /** An output that we hold and that reads otherwise belongs to somebody else now. */
  private stillOurs(item: Item): void {
    if (!item.commandId || (item.slot === OWN_SLOT && item.on === true)) return;
    throw new Error(item.slot !== null && item.slot !== OWN_SLOT ? `${item.point.name} was taken over at priority ${item.slot}` : `${item.point.name} does not read back active any more`);
  }

  release(reason = 'Relays released and disarmed.'): Promise<void> {
    // A write may still be under way: pending stays until the outputs were read. Where nothing was held there is nothing to confirm.
    if (this.armed || this.items.some((i) => i.commandId || i.unseen)) this.release_ = 'pending';
    this.armed = false; // at once, so that queued syncs only release
    this.onChange(this.state());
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
    // The name is a lock: Normal Framework answers 409 while another page or the edge service holds the outputs.
    const start = await this.call('POST', '/api/v2/command', { name: COMMAND_NAME, duration: `${LEASE_S}s` });
    if (start.status === 409) throw new Error(`another page or the edge service holds the outputs`);
    if (!start.ok) throw new Error(`command start HTTP ${start.status}`);
    item.commandId = String((await start.json()).id);
    item.expires = nfNow() + LEASE_S * 1000;
    if (!this.armed) return this.drop(item); // released while the command started
    const write = await this.call('POST', '/api/v2/command/write', {
      command_id: item.commandId,
      cancel_on_conflict: true,
      writes: [{ point: { uuid: item.point.uuid, layer: LAYER }, value: { real: 1 } }],
    });
    const reply = write.ok ? await write.json() : null;
    if (!reply || reply.errors?.length || !reply.writes?.length) {
      throw new Error(`${item.point.name}: write failed (${reply?.errors?.[0]?.error?.message || `HTTP ${write.status}`})`);
    }
    item.changedAt = nfNow();
    if (!(await this.settle(item, () => item.on === true && item.slot === OWN_SLOT))) throw new Error(`${item.point.name}: write accepted, but the output does not read back active`);
    this.say(`${item.role === 'heat' ? 'Heating' : 'Cooling'} call: ${item.point.name} energized.`);
  }

  private async renew(item: Item): Promise<void> {
    if (item.expires - nfNow() > RENEW_BELOW_S * 1000) return;
    const until = nfNow() + LEASE_S * 1000;
    const r = await this.call('POST', `/api/v2/command/${item.commandId}`, { new_expiration: new Date(until).toISOString() });
    if (!r.ok) throw new Error(`${item.point.name}: lease not renewed (HTTP ${r.status})`);
    item.expires = until;
    await this.readBack(item);
    this.stillOurs(item);
  }

  private async drop(item: Item): Promise<void> {
    item.unseen = true;
    if (item.commandId) {
      const r = await this.call('DELETE', `/api/v2/command/${item.commandId}`);
      if (!r.ok && r.status !== 404) throw new Error(`${item.point.name}: release failed (HTTP ${r.status}); the lease ends within ${LEASE_S} s`);
      item.changedAt = nfNow();
      item.commandId = null; // 404: the lease already ended. From here on the platform refuses every write with it, also one under way
    }
    if (!(await this.settle(item, () => item.own === 'empty'))) {
      const over = item.slot !== null && item.slot < OWN_SLOT ? `. Priority ${item.slot} commands the output meanwhile and is left alone` : '';
      throw new Error(item.own === 'held' ? `${item.point.name} is still held at priority ${OWN_SLOT}${over}` : `${item.point.name}: priority ${OWN_SLOT} could not be read, so nobody knows whether it is empty${over}`);
    }
    item.unseen = false;
    this.say(`${item.point.name} released.`);
  }

  private async dropAll(): Promise<void> {
    this.armed = false;
    const failed: string[] = [];
    const asked = this.release_ !== '' || this.items.some((i) => i.commandId || i.unseen);
    for (const i of this.items) {
      if (i.commandId || i.unseen) await this.tracked(i, () => this.drop(i)).catch((e) => failed.push(String(e instanceof Error ? e.message : e)));
    }
    if (asked) this.release_ = failed.length ? 'unknown' : 'confirmed';
    if (failed.length) throw new Error(failed.join('; '));
  }
}

/** What a page says about a release, and who else commands an output. */
export function releaseText(s: RelayState): string {
  if (s.armed) return 'Armed';
  const others = s.relays.filter((r) => r.slot !== null && r.own === 'empty').map((r) => `priority ${r.slot} commands ${r.name}`);
  return s.release === 'pending' ? 'Releasing, not confirmed yet'
    : s.release === 'confirmed' ? `Disarmed, our slot ${OWN_SLOT} seen empty${others.length ? `. Somebody else at ${others.join(' and ')}` : ''}`
      : s.release === 'unknown' ? 'Disarmed, release not confirmed' : 'Disarmed';
}
/** The slots of one output in words: the one that wins and, when that is another one, ours. */
export const slotText = (r: Pick<RelayView, 'slot' | 'own' | 'array'>): string => {
  if (!r.array) return 'not read';
  if (r.slot === null) return 'not held';
  const v = r.array[r.slot - 1];
  return `priority ${r.slot}: ${v === 1 ? 'on' : v === 0 ? 'off' : v}` + (r.slot === OWN_SLOT || r.own === 'empty' ? '' : `, ours at ${OWN_SLOT} ${r.own === 'held' ? 'still set' : 'not readable'}`);
};
