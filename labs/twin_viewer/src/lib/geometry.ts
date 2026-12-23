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

export function surfaceCenter(v: number[]): [number, number, number] {
  const n = v.length / 3;
  let x = 0;
  let y = 0;
  let z = 0;
  for (let i = 0; i < n; i++) {
    x += v[i * 3];
    y += v[i * 3 + 1];
    z += v[i * 3 + 2];
  }
  return [x / n, y / n, z / n];
}

export async function loadGeometry(base = 'streaming/'): Promise<GeometryJson> {
  const r = await fetch(`${base}geometry.json`);
  if (!r.ok) throw new Error('geometry.json unavailable');
  return r.json();
}