import { useEffect, useState } from 'react';
import type { Identity } from './identity';
import type { TwinServer } from './twinServer';

/** The model of a run, or the active one. An answer for another run or server is never returned. */
export function useIdentity(server: TwinServer, runId: string | null, everyMs = 4000): { identity: Identity | null; failed: boolean } {
  const [known, setKnown] = useState<{ server: TwinServer; version: string; identity: Identity | null; failed: boolean } | null>(null);
  const version = runId ? `run:${runId}` : 'active';
  useEffect(() => {
    let off = false;
    let timer = 0;
    let lost = 0;
    const look = async () => {
      try {
        const identity = await server.request<Identity>(`/api/model/identity?version=${encodeURIComponent(version)}`);
        if (off) return;
        lost = 0;
        setKnown({ server, version, identity, failed: false });
        if (runId) return; // the model of a run never changes
      } catch {
        if (off) return;
        if (++lost >= 3 || !runId) setKnown((k) => (k?.server === server && k.version === version && k.identity && lost < 3 ? k : { server, version, identity: null, failed: true }));
      }
      timer = window.setTimeout(look, everyMs);
    };
    void look();
    return () => {
      off = true;
      clearTimeout(timer);
    };
  }, [server, version, runId, everyMs]);
  // Between the end of a run and the answer for the active model the page keeps the model of that run. Its last values belong to it.
  const ended = !runId && known?.version.startsWith('run:') && known.identity;
  return known && known.server === server && (known.version === version || ended) ? known : { identity: null, failed: false };
}
