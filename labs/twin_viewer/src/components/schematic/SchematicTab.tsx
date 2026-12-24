import { type ReactNode, useEffect, useState } from 'react';
import { isShown, parseSchematic, type SchematicDoc, type Values } from '../../lib/schematic';
import { Schematic } from './Schematic';

/** The system of schematic.json with the shared controls above it and the list of its points in the corner. */
export function SchematicTab({ values, children }: { values: Values; children: ReactNode }) {
  const [doc, setDoc] = useState<SchematicDoc | null>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    fetch('./schematic.json', { cache: 'no-store' })
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`schematic.json: HTTP ${r.status}`))))
      .then((raw) => setDoc(parseSchematic(raw)))
      .catch((e) => setError(String((e as Error).message)));
  }, []);
  const bound = doc?.nodes.filter((n) => n.bind && isShown(n, values)) ?? [];
  const wired = Object.keys(values.real).length > 0;
  return (
    <main className="stage plant" data-testid="schematic-tab">
      <div className="strip">{children}</div>
      {error && <p className="bad" role="alert">{error}</p>}
      {doc && <Schematic doc={doc} values={values} />}
      {doc && (
        <details className="points" data-testid="schematic-bindings">
          <summary>Schematic bindings</summary>
          <div>
            <table>
              <thead><tr><th>Node</th><th>Type</th><th className="sim">EnergyPlus</th>{wired && <th className="real">Real</th>}</tr></thead>
              <tbody>
                {bound.map((n) => (
                  <tr key={n.id}><td>{n.id}</td><td>{n.type}</td><td className="sim">{n.bind?.sim ?? ''}</td>{wired && <td className="real">{n.bind?.real ? values.real[n.bind.real]?.name : ''}</td>}</tr>
                ))}
              </tbody>
            </table>
            <a href="schematic.json" target="_blank" rel="noreferrer">schematic.json</a>
          </div>
        </details>
      )}
    </main>
  );
}
