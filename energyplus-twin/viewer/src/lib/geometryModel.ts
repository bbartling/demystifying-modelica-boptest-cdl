/** The shape of a model as GET /api/model/geometry gives it: which answer belongs on the screen, and the triangles that draw it. */

import { ShapeUtils, Vector2 } from 'three';

export type Pair = { entered: number | null; calculated: number | null; difference: number | null; percent: number | null };
export type Enclosure = {
  status: 'closed' | 'turned' | 'open' | 'unknown'; why: string | null; tolerance_m: number; volume: Pair; floor: Pair; convex: boolean | null; method: string; confidence: string; advice: string[];
  problems: { surface: string; kind: 'gap' | 'turned'; why: string }[]; open_edges: { from: number[]; to: number[]; surfaces: string[] }[]; open_edge_count: number;
};
export type Zone = {
  name: string; floor: number; floor_height_m: number; multiplier: number; list_multiplier: number; floor_area_m2: number | null; volume_m3: number | null;
  enclosure?: Enclosure;
  terminals: { name: string; type: string }[]; air_loops: { name: string; type: string }[];
};
export type Surface = { name: string; type: string; zone: string; boundary: string; vertices: number[]; pairing?: 'paired' | 'itself' | 'one_way' | 'missing' | 'size_differs' };
export type Opening = { name: string; type: string; zone: string; parent: string; multiplier: number; vertices: number[] };
export type Shade = { name: string; vertices: number[] };
export type GeometryAnswer = {
  selector: string; version_id: string; sha256: string; geometry_id: string; zones: Zone[]; surfaces: Surface[]; fenestration: Opening[]; shading: Shade[];
  unsupported: { object: string; name: string; why: string }[]; unsupported_left_out: number; truncated: boolean;
  totals: { surfaces: number; fenestration: number; shading: number };
};
export type Asked = { version: string; sha256?: string };

/** An answer may be drawn only if it is about the model that was asked for. */
export function belongsTo(answer: GeometryAnswer, asked: Asked): boolean {
  if (answer.selector !== asked.version) return false;
  if (/^[0-9a-f]{12}$/.test(asked.version) && answer.version_id !== asked.version) return false;
  return !asked.sha256 || answer.sha256 === asked.sha256;
}

type Request = <T>(path: string, options?: { timeoutMs?: number }) => Promise<T>;

/** Calls done once with the geometry of what was asked, or with an error. Never calls it after the returned function ran. */
export function loadGeometry(request: Request, asked: Asked, done: (answer: GeometryAnswer | null, error: string) => void): () => void {
  const off = new AbortController();
  void (async () => {
    try {
      const answer = await request<GeometryAnswer>(asked.version.startsWith('import:') ? `/api/model/imports/${asked.version.slice(7)}/geometry` : `/api/model/geometry?version=${encodeURIComponent(asked.version)}`, { timeoutMs: 60000 });
      if (off.signal.aborted) return;
      if (belongsTo(answer, asked)) done(answer, '');
      else done(null, 'The server answered for another model, so nothing is drawn.');
    } catch (e) {
      if (!off.signal.aborted) done(null, (e as Error).message);
    }
  })();
  return () => off.abort();
}

export const CATEGORIES = ['wall', 'partition', 'roof', 'ceiling', 'floor', 'window', 'door', 'shading'] as const;
export type Category = (typeof CATEGORIES)[number];

export function categoryOf(s: { type: string; boundary?: string }): Category {
  const type = s.type.toLowerCase();
  if (type === 'wall') return s.boundary && /^(surface|zone|space|adiabatic)$/i.test(s.boundary) ? 'partition' : 'wall';
  if (type === 'roof' || type === 'ceiling' || type === 'floor' || type === 'door') return type;
  return type.includes('window') || type.includes('glass') || type === 'glazeddoor' || type.startsWith('tubular') ? 'window' : 'wall';
}

type Point = [number, number, number];
const points = (flat: number[]): Point[] => Array.from({ length: Math.floor(flat.length / 3) }, (_, i) => [flat[3 * i], flat[3 * i + 1], flat[3 * i + 2]]);

/** Unit normal of a flat polygon by the method of Newell, so that a concave one is right too. */
export function normalOf(p: Point[]): Point {
  let x = 0, y = 0, z = 0;
  p.forEach(([ax, ay, az], i) => {
    const [bx, by, bz] = p[(i + 1) % p.length];
    x += (ay - by) * (az + bz);
    y += (az - bz) * (ax + bx);
    z += (ax - bx) * (ay + by);
  });
  const size = Math.hypot(x, y, z);
  return size ? [x / size, y / size, z / size] : [0, 0, 0];
}

/** Triangles of a polygon as indices into its vertices, turned the same way as the polygon. Ear clipping, so concave ones work. */
export function triangulate(flat: number[]): [number, number, number][] {
  const p = points(flat);
  if (p.length < 3) return [];
  const n = normalOf(p);
  const drop = [Math.abs(n[0]), Math.abs(n[1]), Math.abs(n[2])];
  const k = drop.indexOf(Math.max(...drop));
  // Looking down the dropped axis, with the other two in a right-handed order, a positive normal is counterclockwise.
  const u = (k + 1) % 3, v = (k + 2) % 3;
  const flip = n[k] < 0;
  return ShapeUtils.triangulateShape(p.map((q) => new Vector2(q[u], q[v])), []).map(([a, b, c]) => {
    const area = (p[b][u] - p[a][u]) * (p[c][v] - p[a][v]) - (p[b][v] - p[a][v]) * (p[c][u] - p[a][u]);
    return (area < 0) === flip ? [a, b, c] : [a, c, b];
  });
}

/** EnergyPlus has z up and y north; three.js has y up and north away from the viewer. */
export const toScene = ([x, y, z]: Point): Point => [x, z, -y];

export type Batch = { category: Category; positions: Float32Array; lines: Float32Array; zoneOfTriangle: Int32Array };

const RAISED = 0.03; // m, a window or door lies this far before its wall

/**
 * One buffer for each category, so that the number of draw calls does not grow with the building. floor null: every floor and the shading.
 * One floor is drawn open from above, without its roofs and ceilings, so that its zones can be seen.
 */
export function buildBatches(answer: GeometryAnswer, floor: number | null): Batch[] {
  const zoneIndex = new Map(answer.zones.map((z, i) => [z.name, i]));
  const made = new Map<Category, { positions: number[]; lines: number[]; zones: number[] }>();
  const add = (category: Category, flat: number[], zone: number, lift: number) => {
    let batch = made.get(category);
    if (!batch) made.set(category, (batch = { positions: [], lines: [], zones: [] }));
    const n = normalOf(points(flat));
    const p = points(flat).map((q) => toScene([q[0] + n[0] * lift, q[1] + n[1] * lift, q[2] + n[2] * lift]));
    for (const triangle of triangulate(flat)) {
      for (const i of triangle) batch.positions.push(...p[i]);
      batch.zones.push(zone);
    }
    p.forEach((a, i) => batch.lines.push(...a, ...p[(i + 1) % p.length]));
  };
  const shown = (name: string) => {
    const i = zoneIndex.get(name) ?? -1;
    return floor === null || answer.zones[i]?.floor === floor ? i : null;
  };
  for (const s of answer.surfaces) {
    const zone = shown(s.zone);
    const category = categoryOf(s);
    if (zone !== null && (floor === null || (category !== 'roof' && category !== 'ceiling'))) add(category, s.vertices, zone, 0);
  }
  for (const w of answer.fenestration) {
    const zone = shown(w.zone);
    if (zone !== null) add(w.type === 'Door' ? 'door' : 'window', w.vertices, zone, RAISED);
  }
  if (floor === null) for (const s of answer.shading) add('shading', s.vertices, -1, 0);
  return CATEGORIES.filter((c) => made.has(c)).map((category) => {
    const b = made.get(category)!;
    return { category, positions: new Float32Array(b.positions), lines: new Float32Array(b.lines), zoneOfTriangle: Int32Array.from(b.zones) };
  });
}

/** The triangles of one zone, for the highlight. */
export function zoneTriangles(batches: Batch[], zone: number): Float32Array {
  const out: number[] = [];
  for (const b of batches) b.zoneOfTriangle.forEach((z, i) => { if (z === zone) out.push(...b.positions.subarray(9 * i, 9 * i + 9)); });
  return new Float32Array(out);
}

export function bounds(batches: Batch[]): { center: Point; radius: number } {
  const low = [Infinity, Infinity, Infinity], high = [-Infinity, -Infinity, -Infinity];
  for (const b of batches) b.positions.forEach((v, i) => { low[i % 3] = Math.min(low[i % 3], v); high[i % 3] = Math.max(high[i % 3], v); });
  if (!batches.some((b) => b.positions.length)) return { center: [0, 0, 0], radius: 1 };
  return { center: [(low[0] + high[0]) / 2, (low[1] + high[1]) / 2, (low[2] + high[2]) / 2], radius: Math.max(1, Math.hypot(high[0] - low[0], high[1] - low[1], high[2] - low[2]) / 2) };
}

export function floorsOf(answer: GeometryAnswer): { floor: number; height: number }[] {
  const at = new Map<number, number>();
  for (const z of answer.zones) at.set(z.floor, Math.min(z.floor_height_m, at.get(z.floor) ?? Infinity));
  return [...at].sort((a, b) => a[0] - b[0]).map(([floor, height]) => ({ floor, height }));
}

/** Equal reasons together: a hospital has one internal mass in every zone. */
export function unsupportedGroups(rows: GeometryAnswer['unsupported']): { object: string; why: string; names: string[] }[] {
  const out = new Map<string, { object: string; why: string; names: string[] }>();
  for (const r of rows) {
    const key = `${r.object}\n${r.why}`;
    if (!out.has(key)) out.set(key, { object: r.object, why: r.why, names: [] });
    out.get(key)!.names.push(r.name);
  }
  return [...out.values()];
}

/** Edges without a neighbour, and the surfaces to look at: of one zone, or of all. Positions are those of the scene. */
export function faultsOf(answer: GeometryAnswer, zone: string | null, floor: number | null = null): { edges: [Point, Point][]; faces: Float32Array } {
  const zones = answer.zones.filter((z) => (zone === null ? floor === null || z.floor === floor : z.name === zone) && z.enclosure && z.enclosure.problems.length > 0);
  const byName = new Map(answer.surfaces.map((s) => [s.name, s]));
  const faces = zones.flatMap((z) => z.enclosure!.problems).flatMap((p) => {
    const flat = byName.get(p.surface)?.vertices ?? [];
    return triangulate(flat).flatMap((t) => t.flatMap((i) => toScene([flat[3 * i], flat[3 * i + 1], flat[3 * i + 2]])));
  });
  return { edges: zones.flatMap((z) => z.enclosure!.open_edges.map((e): [Point, Point] => [toScene(e.from as Point) as Point, toScene(e.to as Point) as Point])), faces: new Float32Array(faces) };
}

/** What to say about a zone in one line. */
export function enclosureText(z: Zone): string {
  const e = z.enclosure;
  if (!e) return 'This server does not check whether the zone closes.';
  if (e.status === 'closed') return 'Its surfaces close.';
  if (e.status === 'turned') return `Its surfaces close, but ${e.why}.`;
  if (e.status === 'open') return `Its surfaces do not close: ${e.why}. The volume is unknown.`;
  return `It is not known whether its surfaces close: ${e.why}.`;
}
