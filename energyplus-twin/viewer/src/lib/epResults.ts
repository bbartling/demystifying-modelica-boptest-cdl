import { normName } from './geometry';

export type EpMeta = {
  zones: string[];
  surfaces: string[];
  hours: number;
  month: number[];
  day: number[];
  hour: number[];
  outdoor: number[];
};

export type EpResults = {
  meta: EpMeta;
  zoneTemps: Float32Array | null;
  surfTemps: Float32Array | null;
  heat: Float32Array | null;
  zoneIndex: Map<string, number>;
  surfIndex: Map<string, number>;
};

function toFloats(buf: ArrayBuffer | null): Float32Array | null {
  if (!buf || buf.byteLength === 0) return null;
  return new Float32Array(buf);
}

export async function loadEpResults(base = 'streaming/'): Promise<EpResults | null> {
  const metaR = await fetch(`${base}results_meta.json`);
  if (!metaR.ok) return null;
  const meta: EpMeta = await metaR.json();
  const loadBin = async (name: string) => {
    const r = await fetch(`${base}${name}`);
    return r.ok ? r.arrayBuffer() : null;
  };
  const [z, s, h] = await Promise.all([
    loadBin('results_zone_temps.bin'),
    loadBin('results_surf_temps.bin'),
    loadBin('results_heat.bin'),
  ]);
  const zoneIndex = new Map(meta.zones.map((z, i) => [normName(z), i]));
  const surfIndex = new Map((meta.surfaces || []).map((z, i) => [normName(z), i]));
  return {
    meta,
    zoneTemps: toFloats(z),
    surfTemps: toFloats(s),
    heat: toFloats(h),
    zoneIndex,
    surfIndex,
  };
}

export function epValue(arr: Float32Array | null, index: number, hour: number, hours: number): number | null {
  if (!arr || index < 0) return null;
  const i = index * hours + hour;
  if (i < 0 || i >= arr.length) return null;
  const v = arr[i];
  return Number.isFinite(v) ? v : null;
}

/** Map BOPTEST-style sim hours within a year to EP result hour index (0..hours-1). */
export function simHourToEpIndex(simHours: number, epHours: number): number {
  if (!Number.isFinite(simHours) || epHours <= 0) return 0;
  return Math.max(0, Math.min(epHours - 1, Math.floor(simHours) % epHours));
}