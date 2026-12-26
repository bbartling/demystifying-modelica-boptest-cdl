/** Settings of the EnergyPlus twin page: page address first, then twin_config.json beside the page, then the last used value. */

/** One line of bindings.json: a value of the simulator and the point of a real device that measures the same thing. */
export type PointBinding = { id: string; real_point: string; real_unit?: string };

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
  /** Every real point of the page by binding id, zone sensor and relays included. Empty: the page shows the simulator only. */
  bindings: PointBinding[];
  /** ?control=bacnet: read BACnet for comparison only; do not write twin setpoints from this page. */
  basMirror: boolean;
};

/** Older files name three points one by one; these are their binding ids. */
const NAMED = { zone_temp: 'zoneTemp', heat_call: 'heatRelay', cool_call: 'coolRelay' } as const;

export function mergeConfig(search: string, file: Partial<TwinConfig>, lastTwin: string | null): TwinConfig {
  const q = new URLSearchParams(search);
  const bindings = (Array.isArray(file.bindings) ? file.bindings : []).filter((b) => b?.id && b.real_point);
  const bound = (id: string) => bindings.find((b) => b.id === id)?.real_point ?? '';
  const pick = (key: Exclude<keyof TwinConfig, 'bindings'>, ...more: string[]) => [key, ...more].map((k) => q.get(k)?.trim()).find(Boolean) || String(file[key] ?? '').trim();
  const unit = pick('zoneTempUnit', 'bench_unit').toUpperCase();
  const config: TwinConfig = {
    twin: (pick('twin') || lastTwin || '').replace(/\/+$/, ''),
    zoneTemp: pick('zoneTemp', 'bench') || bound('zone_temp'), // bench= is the name from the BOPTEST page
    zoneTempUnit: unit === 'C' || unit === 'F' ? unit : '',
    heatRelay: pick('heatRelay') || bound('heat_call'),
    coolRelay: pick('coolRelay') || bound('cool_call'),
    startAt: pick('startAt') || 'now',
    bindings: [],
    basMirror: q.get('control') === 'bacnet',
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
