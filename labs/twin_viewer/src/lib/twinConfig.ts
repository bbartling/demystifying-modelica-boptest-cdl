/** Settings of the EnergyPlus twin page: page address first, then twin_config.json beside the page, then the last used value. */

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
};

export function mergeConfig(search: string, file: Partial<TwinConfig>, lastTwin: string | null): TwinConfig {
  const q = new URLSearchParams(search);
  const pick = (key: keyof TwinConfig, ...more: string[]) => [key, ...more].map((k) => q.get(k)?.trim()).find(Boolean) || String(file[key] ?? '').trim();
  const unit = pick('zoneTempUnit', 'bench_unit').toUpperCase();
  return {
    twin: (pick('twin') || lastTwin || '').replace(/\/+$/, ''),
    zoneTemp: pick('zoneTemp', 'bench'), // bench= is the name from the BOPTEST page
    zoneTempUnit: unit === 'C' || unit === 'F' ? unit : '',
    heatRelay: pick('heatRelay'),
    coolRelay: pick('coolRelay'),
    startAt: pick('startAt') || 'now',
  };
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
