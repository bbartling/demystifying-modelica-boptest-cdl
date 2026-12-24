export type SurfaceJson = {
  name: string;
  type: string;
  boundary: string;
  host: string;
  v: number[];
};

export type ZoneJson = { name: string; surfaces: SurfaceJson[] };

export type GeometryJson = {
  source: string;
  northAxis: number;
  zones: ZoneJson[];
  shading: SurfaceJson[];
};

export function normName(s: string): string {
  return s.replace(/\s+/g, '').toUpperCase();
}

export function triangulateQuad(v: number[]): [number, number, number, number, number, number, number, number, number][] {
  if (v.length < 12) return [];
  const p = (i: number) => [v[i * 3], v[i * 3 + 1], v[i * 3 + 2]] as [number, number, number];
  const verts = [p(0), p(1), p(2), p(3)];
  if (verts.length === 4) {
    return [
      [...verts[0], ...verts[1], ...verts[2]],
      [...verts[0], ...verts[2], ...verts[3]],
    ];
  }
  return [];
}

/** EP vertex [x,y,z] → Three.js [x, z, -y]: east is right, north is away. Without the minus the house is mirrored. */
export function epToThree(v: number[]): [number, number, number] {
  const n = v.length / 3;
  let x = 0;
  let y = 0;
  let z = 0;
  for (let i = 0; i < n; i++) {
    x += v[i * 3];
    y += v[i * 3 + 1];
    z += v[i * 3 + 2];
  }
  return [x / n, z / n, -y / n];
}

export function surfaceCenter(v: number[]): [number, number, number] {
  return epToThree(v);
}

export type HouseBounds = {
  center: [number, number, number];
  size: [number, number, number];
  minY: number;
  maxY: number;
};

export function houseBounds(geo: GeometryJson): HouseBounds {
  let minX = Infinity;
  let minY = Infinity;
  let minZ = Infinity;
  let maxX = -Infinity;
  let maxY = -Infinity;
  let maxZ = -Infinity;
  for (const zone of geo.zones) {
    for (const s of zone.surfaces) {
      for (let i = 0; i + 2 < s.v.length; i += 3) {
        const [x, y, z] = epToThree(s.v.slice(i, i + 3));
        minX = Math.min(minX, x);
        maxX = Math.max(maxX, x);
        minY = Math.min(minY, y);
        maxY = Math.max(maxY, y);
        minZ = Math.min(minZ, z);
        maxZ = Math.max(maxZ, z);
      }
    }
  }
  const center: [number, number, number] = [(minX + maxX) / 2, (minY + maxY) / 2, (minZ + maxZ) / 2];
  const size: [number, number, number] = [maxX - minX, maxY - minY, maxZ - minZ];
  return { center, size, minY, maxY };
}

export async function loadGeometry(base = 'streaming/'): Promise<GeometryJson> {
  const r = await fetch(`${base}geometry.json`);
  if (!r.ok) throw new Error('geometry.json unavailable');
  return r.json();
}