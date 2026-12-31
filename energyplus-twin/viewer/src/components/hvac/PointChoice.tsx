import { useEffect, useState } from 'react';
import type { TwinServer } from '../../lib/twinServer';
import { Problem, useDoc, useJob } from '../workbench/parts';
import './hvac.css';

type Choice = { mode: 'auto' | 'all' | 'none' | 'chosen'; zones: string[]; types: string[]; orientations: string[]; constructions: string[]; surfaces: string[]; outside: boolean; sides: string[] };
type Doc = { applies: boolean; why?: string; choice: Choice; surfaces: number; points: number; of_surfaces: number; fits: boolean; limit: number; limit_is: string; missing: Record<string, string[]>; available: Record<'zone' | 'type' | 'orientation' | 'construction', Record<string, number>>;
  cost: { other_points: number; mb_a_simulated_day: number; mb_a_day_with_the_others: number }; decided_at?: string | null; restart_needed?: string[]; id: string };
const MODES: [Choice['mode'], string][] = [['auto', 'Automatic: all in a small building, none in a large one'], ['none', 'None'], ['chosen', 'Choose'], ['all', 'All']];
const LISTS = [['zones', 'zone', 'Zones'], ['types', 'type', 'Types'], ['orientations', 'orientation', 'They look to'], ['constructions', 'construction', 'Constructions']] as const;

/** Which surfaces have a temperature inside and outside in the next run, and what that costs. */
export function PointChoice({ server }: { server: TwinServer }) {
  const { doc, error, status, reload } = useDoc<Doc>(server, '/api/model/points');
  const [choice, setChoice] = useState<Choice | null>(null);
  const [preview, setPreview] = useState<Doc | null>(null);
  const [wrong, setWrong] = useState('');
  const [saved, setSaved] = useState(false);
  const { busy, failure, run } = useJob();
  const mine = choice ?? doc?.choice ?? null;
  useEffect(() => {
    if (!choice) return;
    if (choice.mode === 'chosen' && !choice.outside && !LISTS.some(([k]) => choice[k].length) && !choice.surfaces.some((s) => s.trim())) { setPreview(null); setWrong('Choose at least one below, or None or All above.'); return; }
    let off = false;
    const timer = setTimeout(() => void server.request<Doc>('/api/model/points/preview', { body: choice }).then((d) => { if (!off) { setPreview(d); setWrong(''); } }).catch((e) => { if (!off) { setPreview(null); setWrong((e as Error).message); } }), 250);
    return () => { off = true; clearTimeout(timer); };
  }, [choice, server]);
  if (status === 404) return null;
  if (error) return <Problem failure={new Error(error)} onRetry={reload} />;
  if (!doc || !mine) return null;
  if (!doc.applies) return <section className="models-card" data-testid="point-choice"><h2>Surfaces with points</h2><p>{doc.why}</p></section>;
  const seen = choice ? preview : doc;
  const change = (next: Partial<Choice>) => { setSaved(false); setChoice({ ...mine, ...next }); };
  const flip = (list: string[], v: string) => (list.includes(v) ? list.filter((q) => q !== v) : [...list, v]);
  return (
    <section className="models-card" data-testid="point-choice">
      <h2>Surfaces with points</h2>
      <p className="wb-muted">Temperature of the inside and outside face, in every minute of a run. The model has {doc.of_surfaces} surfaces, windows and doors.</p>
      <div role="radiogroup" aria-label="Which surfaces">{MODES.map(([m, t]) => <label key={m} style={{ marginRight: '1rem' }}><input type="radio" name="surface-points" checked={mine.mode === m} onChange={() => change({ mode: m })} /> {t}</label>)}</div>
      {mine.mode === 'chosen' && (
        <div className="pick">
          {LISTS.map(([key, group, title]) => <fieldset key={key}><legend>{title}{mine[key].length ? ` (${mine[key].length})` : ': any'}</legend>{Object.entries(doc.available[group]).sort(([a], [b]) => (a < b ? -1 : 1)).map(([v, n]) => <label key={v}><input type="checkbox" checked={mine[key].includes(v)} onChange={() => change({ [key]: flip(mine[key], v) })} /> {v} <small>{n}</small></label>)}</fieldset>)}
          <fieldset><legend>More</legend>
            <label><input type="checkbox" checked={mine.outside} onChange={() => change({ outside: !mine.outside })} /> only outside walls, roofs and ground floors</label>
            {['inside', 'outside'].map((s) => <label key={s}><input type="checkbox" checked={mine.sides.includes(s)} disabled={mine.sides.length === 1 && mine.sides[0] === s} onChange={() => change({ sides: flip(mine.sides, s) })} /> {s} face</label>)}
            <label>Also by name, one in a line<textarea rows={3} value={mine.surfaces.join('\n')} onChange={(e) => change({ surfaces: e.target.value.split('\n').filter((l, i, a) => l.trim() || i === a.length - 1).slice(0, 4000) })} style={{ width: '100%' }} /></label>
          </fieldset>
        </div>
      )}
      {wrong && <p className="wb-warn" role="alert">{wrong}</p>}
      {seen && (
        <div role="status" data-testid="point-cost">
          <p><b>{seen.surfaces} surfaces, {seen.points} of at most {seen.limit} points.</b>{seen.limit_is !== 'default' && ' The limit was raised for a test on this server.'} The inside and the outside of a surface are two points. About {seen.cost.mb_a_simulated_day} MB more in a simulated day ({seen.cost.mb_a_day_with_the_others} MB with the {seen.cost.other_points} other points).</p>
          {seen.why && <p className="wb-warn">{seen.why}.</p>}
          {Object.entries(seen.missing).map(([k, names]) => <p key={k} className="wb-warn">Not in this model, {k}: {names.join(', ')}.</p>)}
        </div>
      )}
      <button type="button" data-testid="point-save" disabled={!choice || !preview?.fits || !!busy} onClick={() => void run('save', async () => { await server.request('/api/model/points', { method: 'PUT', body: choice }); setChoice(null); setPreview(null); setSaved(true); reload(); })}>Use this for the next run</button>
      {(saved || (doc.restart_needed?.length ?? 0) > 0) && !choice && <p className="wb-warn" data-testid="point-restart">{doc.restart_needed?.length ? `${doc.restart_needed.length} active ${doc.restart_needed.length === 1 ? 'run keeps' : 'runs keep'} the points that it started with. Stop it and start again to get these.` : 'Kept. The next run has these points.'}</p>}
      <Problem failure={failure} />
    </section>
  );
}
