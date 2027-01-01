/** Which BACnet device a point is on, and whether it is still the one a person reviewed. The same rules as edge/nf_ports.js; a test compares the two. */

export type Pin = { uuid: string; object: string; device: { id?: string; net?: number; mac?: string; adr?: string }; /** The unit that the device showed at the review. */ unit?: string };
export type DevicePoint = {
  uuid: string;
  name: string;
  protocolId?: string;
  units?: string;
  attrs?: Record<string, string>;
  hpldata?: { deviceAddress?: { deviceId?: string | number; mac?: string; net?: number; adr?: string; portId?: number } };
};

export function deviceOf(p: DevicePoint) {
  const a = p.hpldata?.deviceAddress ?? {};
  return { id: String(a.deviceId || p.attrs?.device_id || ''), net: Number(a.net || 0), mac: a.mac || '', adr: a.adr || '' };
}
export const deviceText = (d: { id: string; net: number; mac: string }) => (d.id ? `device ${d.id}` : d.mac ? `address ${d.mac}${d.net ? ` on network ${d.net}` : ''}` : 'unknown device');

/** '' when the point is the reviewed one, else what differs. */
export function pinProblem(p: DevicePoint, pin: Pin | undefined): string {
  if (!pin?.uuid || !pin.object || !pin.device) return 'the review did not record which point and device this is';
  if (p.uuid !== pin.uuid) return 'it is another point';
  if (p.protocolId !== pin.object) return `it is ${p.protocolId || 'no BACnet object'}, reviewed was ${pin.object}`;
  const is = deviceOf(p);
  let compared = 0;
  for (const key of ['id', 'net', 'mac', 'adr'] as const) {
    const wanted = pin.device[key];
    if (wanted === undefined || wanted === '') continue;
    if (String(is[key]) !== String(wanted)) return `it is on ${deviceText(is)}, reviewed was ${deviceText({ id: '', net: 0, mac: '', ...pin.device })}`;
    compared += key === 'net' ? 0 : 1;
  }
  return compared ? '' : 'the review did not record the device';
}

/** What a person would confirm in the bindings file after looking at the device. Shown as text; nothing stores it. */
export function pinOf(p: DevicePoint): Pin {
  const { id, net, mac, adr } = deviceOf(p);
  return { uuid: p.uuid, object: p.protocolId ?? '', device: { ...(id ? { id } : {}), ...(net ? { net } : {}), ...(mac ? { mac } : {}), ...(adr ? { adr } : {}) } };
}

/** One point by name, BACnet object (ai.12) or UUID. A name that fits points on several devices is refused, never guessed. */
export function pickPoint<P extends DevicePoint>(points: P[], wanted: string): P {
  const hits = points.filter((p) => p.uuid === wanted || p.name === wanted || p.protocolId === wanted);
  if (hits.length === 1) return hits[0];
  const where = [...new Set(hits.map((p) => deviceText(deviceOf(p))))].slice(0, 4).join(', ');
  throw Object.assign(new Error(`${hits.length} points match "${wanted}"${hits.length ? ` (${where})` : ''}; expected one`), { code: hits.length ? 'point_ambiguous' : 'point_missing' });
}

type Get = (url: string, init?: RequestInit) => Promise<Response>;
/** Every point of a layer, page by page. A list that stops early would hide a second point of the same name. */
export async function allPoints(layer: string, get: Get = (u, i) => fetch(u, i), size = 200): Promise<DevicePoint[]> {
  const found = new Map<string, DevicePoint>();
  for (let page = 0; page < 200; page++) {
    const r = await get(`/api/v1/point/points?page_size=${size}&page_offset=${page * size}&layer=${encodeURIComponent(layer)}`, { cache: 'no-store', signal: AbortSignal.timeout(20000) });
    if (!r.ok) throw new Error(`points HTTP ${r.status}`);
    const body = await r.json();
    const rows = (body.points || []) as DevicePoint[];
    const before = found.size;
    for (const p of rows) found.set(p.uuid, p);
    const total = Number(body.totalCount || 0);
    if (!rows.length || found.size === before || (total ? found.size >= total : rows.length < size)) break;
  }
  return [...found.values()];
}
