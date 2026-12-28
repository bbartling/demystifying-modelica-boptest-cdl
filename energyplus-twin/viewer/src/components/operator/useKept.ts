import { useCallback, useEffect, useRef, useState } from 'react';
import { type ForecastRow, running } from '../../lib/forecast';
import { type Link, linkAfter } from '../../lib/operator';
import type { TwinServer } from '../../lib/twinServer';

export type Kept<T> = { doc: T | null; error: string; status: number; loading: boolean };

/**
 * One document that stays on the screen when it can not be read again, and never stands for another path or server.
 * `round` asks for it again; an answer that comes after the path has changed is ignored.
 */
export function useKept<T>(server: TwinServer, path: string | null, round: string | number = 0): Kept<T> {
  const [known, setKnown] = useState<{ server: TwinServer; path: string; doc: T | null; error: string; status: number } | null>(null);
  useEffect(() => {
    if (!path) return;
    let off = false;
    server.request<T>(path, { timeoutMs: 60000 })
      .then((doc) => { if (!off) setKnown({ server, path, doc, error: '', status: 200 }); })
      .catch((e: Error & { status?: number }) => {
        if (off) return;
        const refused = e.status !== undefined; // the server answered, so what it said before no longer counts
        setKnown((k) => ({ server, path, doc: !refused && k?.server === server && k.path === path ? k.doc : null, error: e.message, status: e.status ?? 0 }));
      });
    return () => { off = true; };
  }, [server, path, round]);
  if (!path || known?.server !== server || known.path !== path) return { doc: null, error: '', status: 0, loading: !!path };
  return { doc: known.doc, error: known.error, status: known.status, loading: false };
}

const EVERY = 5000, BUSY = 1000;

/** The list of forecasts and with it the state of the connection. After a loss the old list stays until load() is called. */
export function useLink(server: TwinServer) {
  const [seen, setSeen] = useState<{ link: Link; list: ForecastRow[] | null; round: number }>({ link: { state: 'first', at: null, error: '' }, list: null, round: 0 });
  const now = useRef(seen);
  now.current = seen;
  const poke = useRef(() => {});
  useEffect(() => {
    let off = false, timer = 0, turn = 0;
    const look = async (fresh = false) => {
      clearTimeout(timer);
      const mine = ++turn;
      let wait = EVERY;
      try {
        const { forecasts } = await server.request<{ forecasts: ForecastRow[] }>('/api/forecasts');
        if (off || mine !== turn) return;
        const before = now.current, link = fresh ? { state: 'ok' as const, at: Date.now(), error: '' } : linkAfter(before.link, { ok: true, now: Date.now() });
        setSeen({ link, list: link.state === 'back' ? before.list : forecasts, round: before.round + Number(fresh) });
        if (link.state === 'ok' && forecasts.some(running)) wait = BUSY;
      } catch (e) {
        if (off || mine !== turn) return;
        const before = now.current, link = linkAfter(before.link, { ok: false, status: (e as { status?: number }).status ?? 0, error: (e as Error).message });
        setSeen({ ...before, link, list: link.state === 'refused' ? null : before.list });
      }
      timer = window.setTimeout(() => void look(), wait);
    };
    poke.current = () => void look(true);
    void look();
    return () => { off = true; clearTimeout(timer); };
  }, [server]);
  return { ...seen, load: useCallback(() => poke.current(), []) };
}
