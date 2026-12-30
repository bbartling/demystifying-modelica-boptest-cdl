import { describe, expect, it } from 'vitest';
import { belongsTo, buildBatches, enclosureText, faultsOf, floorsOf, type GeometryAnswer, loadGeometry, normalOf, toScene, triangulate, unsupportedGroups, zoneTriangles } from './geometryModel';

const answer = (selector: string, sha = 'a'.repeat(64)): GeometryAnswer => ({
  selector, version_id: sha.slice(0, 12), sha256: sha, geometry_id: 'g', zones: [], surfaces: [], fenestration: [], shading: [], unsupported: [],
  unsupported_left_out: 0, truncated: false, totals: { surfaces: 0, fenestration: 0, shading: 0 },
});
/** An L: concave at (1, 1). Area 3. */
const ell = [0, 0, 0, 2, 0, 0, 2, 1, 0, 1, 1, 0, 1, 2, 0, 0, 2, 0];
const area = (flat: number[], t: [number, number, number][]) => t.reduce((sum, [a, b, c]) => {
  const p = (i: number, k: number) => flat[3 * i + k] - flat[3 * a + k];
  return sum + Math.hypot(p(b, 1) * p(c, 2) - p(b, 2) * p(c, 1), p(b, 2) * p(c, 0) - p(b, 0) * p(c, 2), p(b, 0) * p(c, 1) - p(b, 1) * p(c, 0)) / 2;
}, 0);
const reversed = (flat: number[]) => Array.from({ length: flat.length / 3 }, (_, i) => flat.slice(3 * i, 3 * i + 3)).reverse().flat();
const turned = (flat: number[]) => Array.from({ length: flat.length / 3 }, (_, i) => [flat[3 * i], flat[3 * i + 2], flat[3 * i + 1]]).flat();

describe('triangles', () => {
  it('covers a concave polygon exactly, in any plane and either direction', () => {
    for (const flat of [ell, reversed(ell), turned(ell), reversed(turned(ell))]) {
      const t = triangulate(flat);
      expect(t).toHaveLength(4);
      expect(area(flat, t)).toBeCloseTo(3, 9);
      const n = normalOf(Array.from({ length: 6 }, (_, i) => flat.slice(3 * i, 3 * i + 3) as [number, number, number]));
      for (const triangle of t) {
        const own = normalOf(triangle.map((i) => flat.slice(3 * i, 3 * i + 3) as [number, number, number]));
        expect(own[0] * n[0] + own[1] * n[1] + own[2] * n[2]).toBeCloseTo(1, 9);
      }
    }
  });
  it('gives nothing for fewer than three corners', () => expect(triangulate([0, 0, 0, 1, 0, 0])).toEqual([]));
  it('keeps east right and north away', () => expect(toScene([1, 2, 3])).toEqual([1, 3, -2]));
});

const building = (): GeometryAnswer => {
  const zone = (name: string, floor: number) => ({ name, floor, floor_height_m: floor * 3, multiplier: 1, list_multiplier: 1, floor_area_m2: 1, volume_m3: 1, terminals: [], air_loops: [] });
  const wall = [0, 0, 1, 0, 0, 0, 1, 0, 0, 1, 0, 1];
  return {
    ...answer('active'),
    zones: [zone('Low', 0), zone('High', 1)],
    surfaces: [{ name: 's', type: 'Wall', zone: 'Low', boundary: 'Outdoors', vertices: wall }, { name: 't', type: 'Wall', zone: 'High', boundary: 'Surface', vertices: wall }],
    fenestration: [{ name: 'w', type: 'Window', zone: 'Low', parent: 's', multiplier: 1, vertices: wall }],
    shading: [{ name: 'h', vertices: wall }],
  };
};

describe('buffers', () => {
  it('has one buffer for each category and knows the zone of each triangle', () => {
    const all = buildBatches(building(), null);
    expect(all.map((b) => b.category)).toEqual(['wall', 'partition', 'window', 'shading']);
    expect([...all[1].zoneOfTriangle]).toEqual([1, 1]);
    expect(zoneTriangles(all, 0)).toHaveLength(4 * 9);
  });
  it('raises a window out of its wall', () => {
    const window_ = buildBatches(building(), null).find((b) => b.category === 'window')!;
    expect(window_.positions[2]).toBeCloseTo(0.03, 6); // the wall faces south, which is +z on the screen
  });
  it('shows one floor without the shading', () => {
    expect(buildBatches(building(), 1).map((b) => b.category)).toEqual(['partition']);
    expect(floorsOf(building())).toEqual([{ floor: 0, height: 0 }, { floor: 1, height: 3 }]);
  });
  it('opens one floor from above', () => {
    const b = building();
    b.surfaces.push({ name: 'r', type: 'Roof', zone: 'Low', boundary: 'Outdoors', vertices: b.surfaces[0].vertices });
    expect(buildBatches(b, null).map((x) => x.category)).toContain('roof');
    expect(buildBatches(b, 0).map((x) => x.category)).toEqual(['wall', 'window']);
  });
  it('groups equal reasons', () => {
    expect(unsupportedGroups([{ object: 'InternalMass', name: 'a', why: 'x' }, { object: 'InternalMass', name: 'b', why: 'x' }])).toEqual([{ object: 'InternalMass', why: 'x', names: ['a', 'b'] }]);
  });
});

describe('the model that was asked for', () => {
  const held = () => {
    const waiting: ((value: unknown) => void)[] = [];
    const request = (<T,>() => new Promise<T>((resolve) => waiting.push(resolve as (value: unknown) => void))) as <T>(path: string) => Promise<T>;
    return { request, waiting };
  };
  const settle = () => new Promise((r) => setTimeout(r, 0));

  it('ignores a late answer for the version before', async () => {
    const { request, waiting } = held();
    const shown: string[] = [];
    const first = loadGeometry(request, { version: 'baseline' }, (a) => shown.push(a!.selector));
    first();
    loadGeometry(request, { version: 'active' }, (a) => shown.push(a!.selector));
    waiting[1](answer('active'));
    await settle();
    waiting[0](answer('baseline'));
    await settle();
    expect(shown).toEqual(['active']);
  });
  it('refuses an answer about another model', async () => {
    const { request, waiting } = held();
    const got: [unknown, string][] = [];
    loadGeometry(request, { version: 'active', sha256: 'b'.repeat(64) }, (a, e) => got.push([a, e]));
    waiting[0](answer('active'));
    await settle();
    expect(got).toEqual([[null, 'The server answered for another model, so nothing is drawn.']]);
  });
  it('checks selector, version id and hash', () => {
    expect(belongsTo(answer('active'), { version: 'active' })).toBe(true);
    expect(belongsTo(answer('baseline'), { version: 'active' })).toBe(false);
    expect(belongsTo(answer('b'.repeat(12)), { version: 'b'.repeat(12) })).toBe(false);
    expect(belongsTo(answer('a'.repeat(12)), { version: 'a'.repeat(12) })).toBe(true);
    expect(belongsTo(answer('active'), { version: 'active', sha256: 'b'.repeat(64) })).toBe(false);
  });
  it('passes an error on, but not after it was called off', async () => {
    const got: string[] = [];
    const fail = (() => Promise.reject(new Error('no such version'))) as unknown as <T>(path: string) => Promise<T>;
    loadGeometry(fail, { version: 'x' }, (_, e) => got.push(e));
    loadGeometry(fail, { version: 'y' }, (_, e) => got.push(e))();
    await settle();
    expect(got).toEqual(['no such version']);
  });
});

describe('surfaces that do not close', () => {
  const pair = { entered: null, calculated: null, difference: null, percent: null };
  const faulty = (): GeometryAnswer => {
    const g = building();
    g.zones[0].enclosure = { status: 'open', why: '1 edge is met by an odd number of surfaces', tolerance_m: 0.0127, volume: pair, floor: pair, convex: null, method: '', confidence: 'none', advice: [], open_edge_count: 1,
      problems: [{ surface: 's', kind: 'gap', why: 'no other surface meets it' }], open_edges: [{ from: [0, 1, 2], to: [3, 1, 2], surfaces: ['s'] }] };
    return g;
  };
  it('draws the open edges and the surfaces of the zone that has them', () => {
    const f = faultsOf(faulty(), null);
    expect(f.edges).toEqual([[[0, 2, -1], [3, 2, -1]]]);
    expect(f.faces).toHaveLength(18);
    expect(faultsOf(faulty(), 'High').edges).toEqual([]);
    expect(faultsOf(faulty(), null, 1).edges).toEqual([]);
  });
  it('says so in words, and says when nothing was checked', () => {
    const [low, high] = faulty().zones;
    expect(enclosureText(low)).toMatch(/do not close.*volume is unknown/i);
    expect(enclosureText(high)).toMatch(/does not check/);
  });
});
