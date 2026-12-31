/** Settings of the EnergyPlus twin page: page address first, then twin_config.json beside the page, then the last used value. */

import type { Pin } from './binding';

/** One line of bindings.json: a value of the simulator and the point of a real device that measures the same thing. */
export type PointBinding = { id: string; real_point: string; real_unit?: string; /** The reviewed point and device. An output without it is shown and never written. */ pin?: Pin };

export type TwinConfig = {
  /** Address of the twin server, for example http://192.168.1.50:5010. Empty: the server that serves this page. */
  twin: string;
  /** Field sensor: point name, BACnet object (ai.12) or UUID. Normal Framework only. */
  zoneTemp: string;
  zoneTempUnit: 'C' | 'F' | '';
  heatRelay: string;
  coolRelay: string;
  /** Model time at the start of a run: now, MM-DD or MM-DDTHH:MM. */
  startAt: string;
  /** Put on the device to show the engineering pages there too. Otherwise the page links to the twin server. */
  combined: boolean;
  /** Every real point of the page by binding id, zone sensor and relays included. Empty: the page shows the simulator only. */
  bindings: PointBinding[];
};

/** Older files name three points one by one; these are their binding ids. */
const NAMED = { zone_temp: 'zoneTemp', heat_call: 'heatRelay', cool_call: 'coolRelay' } as const;

/** Points of a real device that only the package may name when it only watches. */
const FIELD = ['zoneTemp', 'bench', 'zoneTempUnit', 'bench_unit', 'heatRelay', 'coolRelay'];

/** `readOnly`: the address of the page names no real point then, and an output is dropped wherever it is named. */
export function mergeConfig(search: string, given: Partial<TwinConfig>, lastTwin: string | null, readOnly = __TWIN_READ_ONLY__): TwinConfig {
  const q = new URLSearchParams(search);
  const file = readOnly ? { ...given, heatRelay: '', coolRelay: '', bindings: (Array.isArray(given.bindings) ? given.bindings : []).filter((b) => b?.id !== 'heat_call' && b?.id !== 'cool_call') } : given;
  if (readOnly) FIELD.forEach((k) => q.delete(k));
  const bindings = (Array.isArray(file.bindings) ? file.bindings : []).filter((b) => b?.id && b.real_point);
  const bound = (id: string) => bindings.find((b) => b.id === id)?.real_point ?? '';
  const pick = (key: Exclude<keyof TwinConfig, 'bindings' | 'combined'>, ...more: string[]) => [key, ...more].map((k) => q.get(k)?.trim()).find(Boolean) || String(file[key] ?? '').trim();
  const unit = pick('zoneTempUnit', 'bench_unit').toUpperCase();
  const config: TwinConfig = {
    twin: (pick('twin') || lastTwin || '').replace(/\/+$/, ''),
    zoneTemp: pick('zoneTemp', 'bench') || bound('zone_temp'), // bench= is the name from the BOPTEST page
    zoneTempUnit: unit === 'C' || unit === 'F' ? unit : '',
    heatRelay: pick('heatRelay') || bound('heat_call'),
    coolRelay: pick('coolRelay') || bound('cool_call'),
    startAt: pick('startAt') || 'now',
    combined: file.combined === true,
    bindings: [],
  };
  const named = Object.entries(NAMED).filter(([, key]) => config[key]).map(([id, key]) => ({
    ...bindings.find((b) => b.id === id && b.real_point === config[key]), id, real_point: config[key], ...(id === 'zone_temp' && config.zoneTempUnit ? { real_unit: config.zoneTempUnit } : {}),
  }));
  config.bindings = [...named, ...bindings.filter((b) => !(b.id in NAMED))];
  return config;
}

export async function loadConfig(): Promise<TwinConfig> {
  let file: Partial<TwinConfig> = {};
  try {
    const r = await fetch('./twin_config.json', { cache: 'no-store' });
    if (r.ok) file = await r.json();
  } catch {
    /* the file is optional */
  }
  let last: string | null = null;
  try {
    last = localStorage.getItem('twin_url');
  } catch {
    /* private window */
  }
  return mergeConfig(location.search, file, last);
}
