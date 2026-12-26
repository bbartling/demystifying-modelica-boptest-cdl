import type { Run } from '../lib/twinServer';
import { duration } from '../lib/twinView';

/** Simulated clock, part of the day done and time left. */
export function ProgressBar({ run }: { run: Run | null }) {
  if (!run) return null;
  const at = run.model_time ? new Date(run.model_time.replace(/Z$/, '')) : null;
  const text = at ? at.toLocaleString('en-US', { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false }) : '—';
  const pct = run.progress_pct ?? 0;
  const left = run.finished ? 'done' : run.status === 'stopped' ? 'stopped' : run.status === 'failed' || run.status === 'lost' ? run.status : `${duration(run.eta_s)} left`;
  return (
    <div className="progress sim" data-testid="progress">
      <strong data-testid="sim-clock">{text}</strong>
      <progress max={100} value={pct} aria-label="Part of the run that is done" />
      <span data-testid="progress-text">{pct.toFixed(pct < 10 ? 1 : 0)} % · {left}</span>
    </div>
  );
}
