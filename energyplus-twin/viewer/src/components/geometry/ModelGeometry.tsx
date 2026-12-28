import { Component, type ReactNode, useEffect, useMemo, useState } from 'react';
import { buildBatches, floorsOf, type GeometryAnswer, loadGeometry, unsupportedGroups, type Zone } from '../../lib/geometryModel';
import type { TwinServer } from '../../lib/twinServer';
import { cssVar } from '../../lib/themeVars';
import { colorOf, LABELS } from './colors';
import GeometryScene from './GeometryScene';
import './geometry.css';

const NO_DRAWING = 'The 3D view could not be started in this browser. The zone list still works.';

class DrawingGuard extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  render() {
    return this.state.failed ? <p className="geometry-fallback" role="alert">{NO_DRAWING}</p> : this.props.children;
  }
}

const canDraw = () => {
  try {
    const probe = document.createElement('canvas').getContext('webgl2');
    probe?.getExtension('WEBGL_lose_context')?.loseContext();
    return !!probe;
  } catch {
    return false;
  }
};

const times = (z: Zone) => (z.multiplier * z.list_multiplier === 1 ? '' : ` x ${z.multiplier * z.list_multiplier}`);
const names = (rows: { name: string }[]) => rows.map((r) => r.name).join(', ') || 'none';

type Props = {
  server: TwinServer;
  version: string;
  /** Hash of the model that is meant, where the version is a name such as `active` that can move on. */
  sha256?: string;
  onSelect?: (zone: string | null) => void;
  selected?: string | null;
};

/** The building of one model as its own surfaces describe it. It shows shape only; no value of a run or a measurement is drawn. */
export function ModelGeometry({ server, version, sha256, onSelect, selected = null }: Props) {
  const key = `${server.url}\n${version}\n${sha256 ?? ''}`;
  const [known, setKnown] = useState<{ key: string; answer: GeometryAnswer | null; error: string } | null>(null);
  useEffect(() => loadGeometry(server.request, { version, sha256 }, (answer, error) => setKnown({ key, answer, error })), [server, version, sha256, key]);
  // What was loaded for another model is not shown for a single frame.
  const state = known?.key === key ? known : null;
  if (!state) return <p className="geometry-fallback" role="status" data-testid="geometry-loading">Reading the shape of the model…</p>;
  if (!state.answer) return <p className="geometry-fallback" role="alert">No drawing: {state.error}</p>;
  return <Loaded key={`${key}\n${state.answer.geometry_id}`} answer={state.answer} onSelect={onSelect} selected={selected} />;
}

function Loaded({ answer, onSelect, selected }: { answer: GeometryAnswer; onSelect?: (zone: string | null) => void; selected: string | null }) {
  const [floor, setFloor] = useState<number | null>(null);
  const [drawable] = useState(canDraw);
  const [lost, setLost] = useState(false);
  const floors = useMemo(() => floorsOf(answer), [answer]);
  const batches = useMemo(() => buildBatches(answer, floor), [answer, floor]);
  const zone = answer.zones.findIndex((z) => z.name === selected);
  const chosen = answer.zones[zone];
  const listed = answer.zones.filter((z) => floor === null || z.floor === floor);
  const pick = (name: string | null) => onSelect?.(name === selected ? null : name);
  const groups = unsupportedGroups(answer.unsupported);
  const left = answer.unsupported.length + answer.unsupported_left_out;
  return (
    <section className="geometry" data-testid="model-geometry" data-geometry={answer.geometry_id} data-version={answer.version_id}>
      <div className="geometry-main">
        <div className="geometry-bar">
          <label>Floor{' '}
            <select value={floor ?? ''} onChange={(e) => setFloor(e.target.value === '' ? null : Number(e.target.value))}>
              <option value="">all, with shading</option>
              {floors.map((f, i) => <option key={f.floor} value={f.floor}>{i + 1} (at {f.height.toFixed(1)} m)</option>)}
            </select>
          </label>
          <span className="geometry-note">Model <code>{answer.version_id}</code>. Shape only, no values. Drag to turn, scroll to zoom.</span>
        </div>
        <div className="geometry-stage" role="img" aria-label={`3D view of ${answer.zones.length} zones. The same zones are listed beside it.`}>
          {!batches.length ? <p className="geometry-fallback" role="alert">This model has no surfaces that can be drawn.</p>
            : !drawable || lost ? <p className="geometry-fallback" role="alert">{NO_DRAWING}</p>
              : <DrawingGuard><GeometryScene batches={batches} shape={answer.geometry_id} zone={zone} highlight={cssVar('--accent', '#5b9fd4')}
                  onPick={(i) => answer.zones[i] && pick(answer.zones[i].name)} onLost={() => setLost(true)} /></DrawingGuard>}
        </div>
        <div className="geometry-legend">
          {batches.map((b) => <span key={b.category} style={{ ['--swatch' as string]: colorOf(b.category).color }}>{LABELS[b.category]}</span>)}
        </div>
        {answer.truncated && <p className="geometry-note" role="alert">The model is too large to draw whole: {answer.totals.surfaces} surfaces, {answer.totals.fenestration} windows and doors, {answer.totals.shading} shades, and only part of them is here.</p>}
        {left > 0 && (
          <details className="geometry-unsupported">
            <summary>{left} {left === 1 ? 'object is' : 'objects are'} not drawn</summary>
            <ul>{groups.map((g) => <li key={`${g.object} ${g.why}`}>{g.names.length} {g.object}: {g.why} ({g.names.slice(0, 3).join(', ')}{g.names.length > 3 ? ', …' : ''})</li>)}</ul>
            {answer.unsupported_left_out > 0 && <p>{answer.unsupported_left_out} more are not listed.</p>}
          </details>
        )}
      </div>
      <div className="geometry-side">
        <strong>{listed.length} {listed.length === 1 ? 'zone' : 'zones'}</strong>
        <ul className="geometry-zones" aria-label="Zones">
          {listed.map((z) => <li key={z.name}><button type="button" aria-pressed={z.name === selected} onClick={() => pick(z.name)}>{z.name}{times(z)}</button></li>)}
        </ul>
        {chosen ? (
          <p className="geometry-detail" role="status">
            <strong>{chosen.name}</strong>{floor !== null && chosen.floor !== floor && ' (on another floor)'}. Terminals: {names(chosen.terminals)}. Air loop: {names(chosen.air_loops)}.
            {chosen.multiplier * chosen.list_multiplier !== 1 && ` Stands for ${chosen.multiplier * chosen.list_multiplier} zones and is drawn once.`}
          </p>
        ) : <p className="geometry-note">Pick a zone in the list or in the view.</p>}
      </div>
    </section>
  );
}
