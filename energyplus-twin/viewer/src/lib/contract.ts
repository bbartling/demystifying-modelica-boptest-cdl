/** Which parts of this page the connected twin server can serve, by the list of calls it publishes. Older servers publish fewer. */
import type { TwinServer } from './twinServer';

export type Feature = 'live' | 'operator' | 'models' | 'edit' | 'heat' | 'gl14' | 'annual' | 'fits' | 'forecast' | 'following';
/** Without these calls the page of the feature would fail on a click. */
export const NEEDS: Record<Feature, string[]> = {
  live: ['/api/runs', '/api/runs/{run_id}', '/api/runs/{run_id}/values', '/api/runs/{run_id}/inputs', '/api/runs/{run_id}/stop'],
  operator: ['/api/model/graph', '/api/model/geometry', '/api/forecasts', '/api/diagnosis/references'],
  models: ['/api/config'],
  edit: ['/api/model/history', '/api/model/candidates', '/api/model/imports'],
  heat: ['/api/model/physics', '/api/model/physics/preview'],
  gl14: ['/api/calibration/guideline14'],
  annual: ['/api/annual', '/api/experiments/{experiment_id}'],
  fits: ['/api/calibration/fits', '/api/calibration/plans'],
  forecast: ['/api/forecasts', '/api/traces'],
  following: ['/api/live', '/api/live/trend'],
};
export type Contract = { state: 'waiting' | 'known' | 'silent' | 'unknown'; version: string; paths: Set<string>; error: string; at: number | null };
export const NO_CONTRACT: Contract = { state: 'waiting', version: '', paths: new Set(), error: '', at: null };
const same = (p: string) => p.replace(/\{[^}]+\}/g, '{}'); // the name of a parameter is no difference

export async function readContract(server: TwinServer): Promise<Contract> {
  try {
    const doc = await server.request<{ info?: { version?: string }; paths?: Record<string, unknown> }>('/openapi.json');
    const paths = Object.keys(doc.paths ?? {});
    if (!paths.length) return { ...NO_CONTRACT, state: 'unknown', error: 'it lists no calls', at: Date.now() };
    return { state: 'known', version: doc.info?.version ?? '', paths: new Set(paths.map(same)), error: '', at: Date.now() };
  } catch (e) {
    const status = (e as { status?: number }).status;
    return { ...NO_CONTRACT, state: status ? 'unknown' : 'silent', error: (e as Error).message, at: status ? Date.now() : null };
  }
}

export const missing = (c: Contract, f: Feature): string[] => (c.state === 'known' ? NEEDS[f].filter((p) => !c.paths.has(same(p))) : []);

/** What stands in the place of a page that can not work, or '' when it can. */
export function gateText(c: Contract, f: Feature, where: string): string {
  if (c.state === 'silent') return `${where} does not answer, so nothing can be shown here. ${c.error}`;
  const lost = missing(c, f);
  if (!lost.length) return '';
  return `${where}${c.version ? ` runs version ${c.version}, which` : ''} does not have this page's data: ${lost.join(', ')}. It needs a newer twin server. Everything else on this page keeps working.`;
}
