import { type Score, toneOf } from '../lib/identity';

const INPUT: Record<string, string> = { text: 'model text', weather: 'weather file', engine: 'EnergyPlus' };
const STATE = { same: 'same', changed: 'changed', different: 'different', unknown: 'not known' };

/** The one way this page speaks about a calibration score. The server decides; nothing is concluded here. */
export function ScoreBadge({ score, detail = false }: { score: Score | null | undefined; detail?: boolean }) {
  if (!score) return <span className="score-badge warn" data-testid="score-badge">Score not known</span>;
  const which = score.changed_inputs.filter((k) => k !== 'text' || score.status === 'changed').map((k) => INPUT[k] ?? k).join(', ');
  const badge = <span className={`score-badge ${toneOf(score)}`} data-testid="score-badge" data-status={score.status} title={score.reason}>{score.label}{which && score.status === 'changed' ? `: ${which}` : ''}</span>;
  if (!detail) return badge;
  return (
    <div className="score-detail" data-testid="score-detail">
      <p>{badge} {score.reason}.</p>
      <p>{Object.entries(score.inputs).map(([k, v]) => <span key={k}>{INPUT[k] ?? k}: <b>{STATE[v] ?? v}</b> </span>)}</p>
      <small>{score.scope}{score.decided ? ` Decided ${score.decided}.` : ''}</small>
    </div>
  );
}
