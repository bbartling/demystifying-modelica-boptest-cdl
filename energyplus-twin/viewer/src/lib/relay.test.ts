import { beforeEach, describe, expect, it } from 'vitest';
import { activeSlot, gateCalls, holds, LEASE_S, relayConfig, RelayController, releaseText, resolveRelay, slotText } from './relay';

const point = (name: string, object: string) => ({
  name,
  uuid: `uuid-${object}`,
  protocolId: object,
  attrs: { prop_description: `${name} command` },
  hpldata: { deviceAddress: { mac: 'AAAAAAAA', net: 7, adr: 'Bw==', portId: 1 } },
});
const points = [point('RELAY 1', 'bo.1'), point('RELAY 2', 'bo.2'), point('TEMP', 'ai.3')];

/** Small Normal Framework: commands, leases, one priority array per output (writes land in slot 12). */
function fakeNf() {
  const slots: Record<string, (number | null)[]> = { 'bo.1': Array(16).fill(null), 'bo.2': Array(16).fill(null) };
  const commands = new Map<string, { name: string; objects: string[] }>();
  const log: { method: string; path: string; body?: Record<string, unknown> }[] = [];
  // The device takes a write or a release only a moment after Normal Framework has answered: here, between two reads.
  const late: { reads: number; apply: () => void }[] = [];
  const later = (apply: () => void) => late.push({ reads: 3, apply });
  const tick = () => late.splice(0).forEach((x) => (x.reads-- > 0 ? late.push(x) : x.apply()));
  const nf = { slots, commands, log, nextId: 1, failWrite: false, failDelete: false, stuck: false, keep: false, lostReads: 0 };
  const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
  const fetcher = async (url: string, init?: RequestInit) => {
    const u = new URL(url, 'http://nf');
    const method = init?.method || 'GET';
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    if (method !== 'GET') log.push({ method, path: u.pathname, body });
    if (u.pathname.endsWith('/point/points')) return json({ points });
    if (u.pathname.endsWith('/readproperty')) {
      tick();
      if (nf.lostReads-- > 0) return new Response('', { status: 503 });
      const s = slots[`bo.${u.searchParams.get('object_id.instance')}`];
      if (u.searchParams.get('property_id') === 'PROP_PRIORITY_ARRAY') {
        return json({ value: { array: s.map((v) => (v === null ? { null: true, array: [] } : { enumerated: v, array: [] })) } });
      }
      return json({ value: { enumerated: s.find((v) => v !== null) ?? 0, array: [] } });
    }
    if (method === 'POST' && u.pathname === '/api/v2/command') {
      if ([...commands.values()].some((c) => c.name === body.name)) return new Response('', { status: 409 });
      const id = String(nf.nextId++);
      commands.set(id, { name: body.name, objects: [] });
      return json({ id });
    }
    if (method === 'POST' && u.pathname === '/api/v2/command/write') {
      if (!commands.has(String(body.command_id))) return new Response('', { status: 404 });
      if (nf.failWrite) return json({ writes: [], errors: [{ error: { message: 'device offline' } }] });
      const object = body.writes[0].point.uuid.replace('uuid-', '');
      if (!nf.stuck) later(() => (slots[object][11] = body.writes[0].value.real));
      commands.get(body.command_id)!.objects.push(object);
      return json({ writes: body.writes, errors: [] });
    }
    const id = u.pathname.split('/').pop()!;
    if (method === 'POST') return json({});
    if (nf.failDelete) return new Response('', { status: 503 });
    if (!commands.has(id)) return new Response('', { status: 404 });
    if (!nf.keep) commands.get(id)!.objects.forEach((o) => later(() => (slots[o][11] = null)));
    commands.delete(id);
    return json({});
  };
  return Object.assign(nf, { fetcher });
}

const pin = (object: string) => ({ point: object, pin: { uuid: `uuid-${object}`, object, device: { net: 7, adr: 'Bw==' } } });
const REVIEWED = { heat: pin('bo.1'), cool: pin('bo.2') };
const HEAT = { heat: true, cool: false };
const COOL = { heat: false, cool: true };
const OFF = { heat: false, cool: false };

describe('relay configuration', () => {
  it('has no default', () => {
    expect(relayConfig('')).toEqual({});
    expect(relayConfig('?heatRelay=bo.1&coolRelay=RELAY%202')).toEqual({ heat: { point: 'bo.1' }, cool: { point: 'RELAY 2' } });
  });
  it('accepts exactly one binary output', () => {
    expect(resolveRelay(points, 'bo.1').uuid).toBe('uuid-bo.1');
    expect(resolveRelay(points, 'RELAY 2').query).toContain('device_address.net=7');
    expect(() => resolveRelay(points, 'TEMP')).toThrow(/not a BACnet binary output/);
    expect(() => resolveRelay(points, 'nope')).toThrow(/0 points/);
    expect(() => resolveRelay([...points, points[0]], 'bo.1')).toThrow(/2 points/);
  });
  it('reads the highest occupied slot', () => {
    expect(activeSlot([{ null: true }, { enumerated: 1 }, { enumerated: 0 }])).toEqual({ slot: 2, value: 1 });
    expect(activeSlot([{ null: true }])).toBeNull();
  });
});

describe('call gating', () => {
  const s = { status: 'running', cdlMode: true, callHeat: true, callCool: false };
  it('follows only a running CDL session', () => {
    expect(gateCalls(s)).toEqual(HEAT);
    expect(gateCalls({ ...s, callHeat: false, callCool: true })).toEqual(COOL);
    for (const status of ['idle', 'paused', 'stopped', 'stale', 'unavailable']) expect(gateCalls({ ...s, status })).toEqual(OFF);
    expect(gateCalls({ ...s, cdlMode: false })).toEqual(OFF);
    expect(gateCalls({ ...s, callHeat: null })).toEqual(OFF);
    expect(gateCalls({ ...s, callCool: true })).toEqual(OFF); // never both
  });
});

describe('relay controller', () => {
  let nf: ReturnType<typeof fakeNf>;
  let relay: RelayController;
  beforeEach(async () => {
    nf = fakeNf();
    relay = new RelayController(REVIEWED, () => undefined, nf.fetcher, async () => undefined);
    await relay.load();
  });

  it('writes nothing until it is armed', async () => {
    expect(relay.state().relays.map((r) => [r.role, r.on, r.slot])).toEqual([['heat', false, null], ['cool', false, null]]);
    await relay.sync(HEAT);
    expect(nf.log).toEqual([]);
  });
  it('energizes with a short lease, reads back, and releases when the call ends', async () => {
    await relay.arm();
    await relay.sync(HEAT);
    expect(relay.state().relays[0]).toMatchObject({ on: true, slot: 12 });
    expect(nf.log.map((l) => `${l.method} ${l.path}`)).toEqual(['POST /api/v2/command', 'POST /api/v2/command/write']);
    expect(nf.log[0].body).toEqual({ name: 'eplus-twin-output', duration: `${LEASE_S}s` });
    expect(nf.log[1].body).toEqual({
      command_id: '1', cancel_on_conflict: true, writes: [{ point: { uuid: 'uuid-bo.1', layer: 'default' }, value: { real: 1 } }],
    });
    expect(relay.state().relays[0]).toMatchObject({ on: true, slot: 12, leased: true });
    await relay.sync(OFF);
    expect(nf.log.at(-1)).toMatchObject({ method: 'DELETE', path: '/api/v2/command/1' });
    expect(relay.state()).toMatchObject({ armed: true, error: false });
    expect(relay.state().relays[0]).toMatchObject({ on: false, slot: null, leased: false });
  });
  it('changes from heating to cooling without overlap', async () => {
    await relay.arm();
    await relay.sync(HEAT);
    await relay.sync(COOL);
    expect(nf.log.map((l) => l.method)).toEqual(['POST', 'POST', 'DELETE', 'POST', 'POST']);
    expect([nf.slots['bo.1'][11], nf.slots['bo.2'][11]]).toEqual([null, 1]);
  });
  it('releases and disarms on request, and stays off', async () => {
    await relay.arm();
    await relay.sync(HEAT);
    await relay.release();
    await relay.sync(HEAT);
    expect(relay.state().armed).toBe(false);
    expect(nf.commands.size).toBe(0);
    expect(nf.slots['bo.1']).toEqual(Array(16).fill(null));
  });
  it('a release overtakes a sync that is still waiting', async () => {
    await relay.arm();
    void relay.sync(HEAT);
    await relay.release();
    expect(nf.commands.size).toBe(0);
    expect(nf.slots['bo.1'][11]).toBeNull();
  });
  it('refuses an output that someone else holds and leaves it alone', async () => {
    nf.slots['bo.2'][7] = 1;
    await relay.arm();
    expect(relay.state()).toMatchObject({ armed: false, error: true });
    expect(relay.state().message).toMatch(/priority 8/);
    expect(nf.log).toEqual([]);
    expect(nf.slots['bo.2'][7]).toBe(1);
  });
  it('releases and disarms when the write fails or does not read back', async () => {
    for (const fault of ['failWrite', 'stuck'] as const) {
      nf[fault] = true;
      await relay.arm();
      await relay.sync(HEAT);
      expect(relay.state()).toMatchObject({ armed: false, error: true });
      expect(nf.commands.size).toBe(0);
      nf[fault] = false;
    }
  });
  it('survives a lost read, but not three in a row', async () => {
    await relay.arm();
    nf.lostReads = 2;
    await relay.sync(HEAT);
    expect(relay.state()).toMatchObject({ armed: true, error: false });
    expect(nf.slots['bo.1'][11]).toBe(1);
    await relay.sync(OFF);
    nf.lostReads = 3;
    await relay.sync(HEAT);
    expect(relay.state()).toMatchObject({ armed: false, error: true });
    expect(nf.commands.size).toBe(0);
  });
  it('retries a release that failed', async () => {
    await relay.arm();
    await relay.sync(HEAT);
    nf.failDelete = true;
    await relay.release();
    expect(relay.state()).toMatchObject({ armed: false, error: true });
    nf.failDelete = false;
    await relay.sync(HEAT);
    expect(nf.commands.size).toBe(0);
  });
  it('refuses a relay that another page drives', async () => {
    nf.commands.set('99', { name: 'eplus-twin-output', objects: [] });
    await relay.arm();
    await relay.sync(HEAT);
    expect(relay.state().message).toMatch(/another page/);
    expect([...nf.commands.keys()]).toEqual(['99']);
  });
  it('arms only what was reviewed, on the device it was reviewed on', async () => {
    const wrong = [
      { heat: { point: 'bo.1' }, cool: REVIEWED.cool },
      { ...REVIEWED, heat: { ...REVIEWED.heat, pin: { ...REVIEWED.heat.pin, device: { net: 8, adr: 'Bw==' } } } },
      { ...REVIEWED, heat: { ...REVIEWED.heat, pin: { ...REVIEWED.heat.pin, uuid: 'other' } } },
      { ...REVIEWED, heat: { ...REVIEWED.heat, pin: { ...REVIEWED.heat.pin, device: {} } } },
    ];
    for (const w of wrong) {
      const r = new RelayController(w, () => undefined, nf.fetcher, async () => undefined);
      await r.load();
      expect(r.state().relays[0].on).toBe(false); // it is shown
      await r.arm();
      await r.sync(HEAT);
      expect(r.state().message).toMatch(/not approved/);
    }
    expect(nf.log).toEqual([]);
  });
  it('gives up an output that somebody else takes over, and leaves the other slot alone', async () => {
    await relay.arm();
    await relay.sync(HEAT);
    nf.slots['bo.1'][4] = 0;
    (relay as unknown as { lastRead: number }).lastRead = 0; // the next look is due
    await relay.sync(HEAT);
    expect(relay.state()).toMatchObject({ armed: false, error: true });
    expect(relay.state().message).toMatch(/taken over at priority 5/);
    expect(nf.commands.size).toBe(0);
    expect(nf.slots['bo.1'][4]).toBe(0);
  });
  it('gives the command back when it was released while the command started', async () => {
    await relay.arm();
    const plain = nf.fetcher;
    (relay as unknown as { fetcher: typeof plain }).fetcher = async (url, init) => {
      const r = await plain(url, init);
      if (init?.method === 'POST' && url === '/api/v2/command') void relay.release();
      return r;
    };
    await relay.sync(HEAT);
    await relay.release();
    expect(nf.commands.size).toBe(0);
    expect(nf.log.some((l) => l.path.endsWith('/write'))).toBe(false);
  });
  it('says that it is releasing until the outputs were seen free, also behind a stalled write', async () => {
    let go = () => {};
    let here = () => {};
    const reached = new Promise<void>((r) => { here = r; });
    const held = new Promise<void>((r) => { go = r; });
    const seen: string[] = [];
    relay = new RelayController(REVIEWED, (s) => { seen.push(s.release); }, async (url, init) => {
      if (url === '/api/v2/command/write') { here(); await held; }
      return nf.fetcher(url, init);
    }, async () => undefined);
    await relay.load();
    await relay.arm();
    expect(relay.state().release).toBe('');
    const sync = relay.sync(HEAT);
    await reached;
    const released = relay.release();
    expect([relay.state().armed, relay.state().release, seen.at(-1)]).toEqual([false, 'pending', 'pending']);
    go();
    await Promise.all([sync, released]);
    expect([relay.state().release, nf.slots['bo.1'][11], nf.commands.size]).toEqual(['confirmed', null, 0]);
    await relay.sync(HEAT);
    expect(nf.slots['bo.1'][11]).toBeNull();
  });
  it('has nothing to confirm when nothing was ever held', async () => {
    const nf = fakeNf();
    const seen: string[] = [];
    const relay = new RelayController(REVIEWED, (s) => { seen.push(s.release); }, nf.fetcher, async () => undefined);
    void relay.load();
    await relay.release('Another building: relays released and disarmed.');
    expect(new Set(seen)).toEqual(new Set(['']));
    const armed = relay.arm(); // a release that comes behind an arming still wins
    await relay.release();
    await armed;
    expect([relay.state().armed, relay.state().release, nf.commands.size]).toEqual([false, '', 0]);
  });

  it('a release that fails, or that nobody could see, is unknown and not confirmed', async () => {
    await relay.arm();
    await relay.sync(HEAT);
    nf.failDelete = true;
    await relay.release();
    expect([relay.state().armed, relay.state().release, relay.state().error]).toEqual([false, 'unknown', true]);
    await relay.arm(); // it is still held, so nobody arms it again
    expect(relay.state().armed).toBe(false);
    nf.failDelete = false;
    await relay.sync(OFF);
    expect([relay.state().release, nf.slots['bo.1'][11]]).toEqual(['confirmed', null]);
    await relay.arm();
    await relay.sync(HEAT);
    nf.lostReads = 1000;
    await relay.release();
    expect(relay.state().release).toBe('unknown');
    nf.lostReads = 0;
    await relay.sync(OFF);
    expect(relay.state().release).toBe('confirmed');
  });
  it('a write that the page gave up on can not land after its release', async () => {
    let late: () => Promise<Response> = async () => new Response();
    relay = new RelayController(REVIEWED, () => undefined, async (url, init) => {
      if (url === '/api/v2/command/write') { late = () => nf.fetcher(url, init); throw new Error('timed out'); }
      return nf.fetcher(url, init);
    }, async () => undefined);
    await relay.load();
    await relay.arm();
    await relay.sync(HEAT);
    expect([relay.state().armed, relay.state().release, nf.commands.size]).toEqual([false, 'confirmed', 0]);
    expect((await late()).status).toBe(404);
    expect(nf.slots['bo.1'][11]).toBeNull();
  });
  it('checks the released slot even under an override', async () => {
    await relay.arm();
    await relay.sync(HEAT);
    nf.slots['bo.1'][4] = 0;
    await relay.release();
    expect(relay.state().release === 'confirmed' && nf.slots['bo.1'][11] !== null).toBe(false);
    expect([relay.state().release, nf.slots['bo.1'][11], nf.slots['bo.1'][4]]).toEqual(['confirmed', null, 0]); // it waited for the device, and left the other alone
    expect(releaseText(relay.state())).toMatch(/slot 12 seen empty.*priority 5 commands RELAY 1/);
  });
  it('a slot that stays set behind an override is not confirmed, also when the override goes', async () => {
    await relay.arm();
    await relay.sync(HEAT);
    nf.keep = true; // the command ends, the value stays in the device
    nf.slots['bo.1'][4] = 0;
    await relay.release();
    expect(relay.state()).toMatchObject({ armed: false, release: 'unknown', error: true });
    expect(relay.state().relays[0]).toMatchObject({ slot: 5, own: 'held', on: false });
    expect(relay.state().message).toMatch(/still held at priority 12. Priority 5/);
    expect(slotText(relay.state().relays[0])).toBe('priority 5: off, ours at 12 still set');
    nf.slots['bo.1'][4] = null;
    await relay.sync(OFF);
    expect(relay.state()).toMatchObject({ release: 'unknown' });
    expect(relay.state().relays[0]).toMatchObject({ slot: 12, own: 'held', on: true });
    nf.slots['bo.1'][11] = null;
    await relay.sync(OFF);
    expect(relay.state()).toMatchObject({ release: 'confirmed' });
  });
  it('a slot that can not be read, or an array that is not whole, proves nothing', async () => {
    for (const spoil of [(a: unknown[]) => { a[11] = {}; }, (a: unknown[]) => { a[11] = { enumerated: 'x' }; }, (a: unknown[]) => { a[11] = null; }, (a: unknown[]) => a.pop()]) {
      nf = fakeNf();
      let bad = false;
      relay = new RelayController(REVIEWED, () => undefined, async (url, init) => {
        const r = await nf.fetcher(url, init);
        if (!bad || !url.includes('PROP_PRIORITY_ARRAY')) return r;
        const body = await r.json();
        spoil(body.value.array);
        return new Response(JSON.stringify(body));
      }, async () => undefined);
      await relay.load();
      await relay.arm();
      await relay.sync(HEAT);
      bad = true;
      await relay.release();
      expect(relay.state()).toMatchObject({ armed: false, release: 'unknown' });
      await relay.arm(); // and what can not be read is not armed
      expect(relay.state().armed).toBe(false);
      bad = false;
      await relay.sync(OFF);
      expect(relay.state().release).toBe('confirmed');
    }
  });
  it('releases when the page goes away', async () => {
    await relay.arm();
    await relay.sync(HEAT);
    relay.abandon();
    await Promise.resolve();
    expect(nf.log.at(-1)).toMatchObject({ method: 'DELETE' });
    expect(nf.commands.size).toBe(0);
  });
});

describe('what is known after a failure', () => {
  it('says that the lease is over when its time is over', () => {
    expect(holds({ leased: true, until: 1000 }, 999)).toBe(true);
    expect(holds({ leased: true, until: 1000 }, 1000)).toBe(false);
    expect(holds({ leased: false, until: 5000 }, 1000)).toBe(false);
  });
  it('keeps no time of a read that failed', async () => {
    const nf = fakeNf();
    const relay = new RelayController(REVIEWED, () => undefined, nf.fetcher, async () => undefined);
    await relay.load();
    expect(relay.state().relays[0].readAt).not.toBeNull();
    nf.lostReads = 99;
    await relay.load();
    for (const r of relay.state().relays) expect([r.array, r.readAt]).toEqual([null, null]);
    expect(relay.state().error).toBe(true);
  });
});
