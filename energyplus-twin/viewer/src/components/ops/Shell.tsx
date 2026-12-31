import './ops.css';
import { Component, type ReactNode, useEffect, useState } from 'react';
import { ago } from '../../lib/ops';

export const BUILD = __TWIN_BUILD__;

/** After an update a browser can still hold parts of the package before. Both name their build. */
export function useStaleBuild(): string {
  const [text, setText] = useState('');
  useEffect(() => {
    let off = false;
    const look = async () => {
      const r = await fetch('./build.json', { cache: 'no-store' }).catch(() => null);
      const doc = r?.ok ? await r.json().catch(() => null) : null;
      if (!off && doc?.build && doc.build !== BUILD) setText(`This page is build ${BUILD}, and the server now has build ${doc.build}.`);
    };
    const lost = () => setText('A part of this page is not on the server any more. It was probably updated.');
    void look();
    const id = setInterval(look, 300000);
    window.addEventListener('vite:preloadError', lost);
    return () => { off = true; clearInterval(id); window.removeEventListener('vite:preloadError', lost); };
  }, []);
  return text;
}

type Head = { host: 'edge' | 'engineering'; mode: string; owner: string; simulation: string; answeredAt: number | null; now: number; link: string | null };
export function WorkspaceHead({ host, mode, owner, simulation, answeredAt, now, link }: Head) {
  return (
    <div className="ops-head" data-testid="workspace" data-host={host}>
      <strong>{host === 'edge' ? 'Edge · Live operations' : 'Engineering · Simulation only'}</strong>
      <span data-testid="mode">{mode}</span>
      {host === 'edge' && <span data-testid="owner">Outputs: {owner}</span>}
      <span data-testid="sim-host">Simulation on {simulation}, answered {ago(answeredAt, now)}</span>
      {link && <a href={link} target="_blank" rel="noopener noreferrer" data-testid="engineering-link">Engineering workspace ↗</a>}
      <small title="Build of this page">build {BUILD}</small>
    </div>
  );
}

export const NextStep = ({ children, action }: { children: ReactNode; action?: ReactNode }) => <div className="ops-next" role="status" data-testid="next-step">{children} {action}</div>;
export const Closed = ({ text }: { text: string }) => <main className="ops-page" data-testid="unsupported"><h1>Not available with this twin server</h1><p>{text}</p></main>;

/** A page part that fails to load or draw must say so and leave the rest alone. */
export class Guarded extends Component<{ children: ReactNode }, { failed: string }> {
  state = { failed: '' };
  static getDerivedStateFromError(e: Error) { return { failed: e.message }; }
  render() {
    if (!this.state.failed) return this.props.children;
    return <main className="ops-page" data-testid="page-failed"><h1>This part of the page could not be shown</h1><p>{this.state.failed}</p><button type="button" onClick={() => location.reload()}>Reload the page</button></main>;
  }
}
