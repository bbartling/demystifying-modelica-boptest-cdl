/**
 * The run that this page started, from the click on. Its id is stored the moment it is known and is forgotten only when the server has said
 * that the run is over or that it knows no such run. A read that fails changes nothing: it is asked again. No React here, so all of it is tested.
 */
import type { Run, Sample, TwinServer } from './twinServer';

export type Kept = { url: string; id: string | null; clock: 'live' | 'fast' };
/**
 * none: no run. starting: a start was sent. lost: a start was sent and nothing came back. pending: the run exists and was not read yet.
 * known: read at least once. gone: the server knows no such run.
 */
export type WatchState = { phase: 'none' | 'starting' | 'lost' | 'pending' | 'known' | 'gone'; id: string | null; clock: 'live' | 'fast'; run: Run | null; sample: Sample | null; stepAt: number | null; failed: number; error: string; stopping: boolean; found: string[] | null };
type Box = Pick<Storage, 'getItem' | 'setItem' | 'removeItem'>;

export const KEY = 'twin_run';
const EMPTY: WatchState = { phase: 'none', id: null, clock: 'live', run: null, sample: null, stepAt: null, failed: 0, error: '', stopping: false, found: null };
/** The server has finished with it. 'stopping' is not over yet. */
export const isOver = (r: Run | null) => r !== null && (r.finished || ['stopped', 'failed', 'lost'].includes(r.status));
/** While this holds, no other start is offered. */
export const isHeld = (s: WatchState) => s.phase === 'starting' || s.phase === 'lost' || s.phase === 'pending' || (s.phase === 'known' && !isOver(s.run));
/** An error of a request that may have reached the server all the same. */
export const mayHaveStarted = (e: unknown) => (e as { unanswered?: boolean }).unanswered === true;

export class RunWatch {
  state: WatchState = EMPTY;
  private readonly server: Pick<TwinServer, 'url' | 'run' | 'sample' | 'runsOf'>;
  private readonly box: Box;
  private readonly changed: (s: WatchState) => void;
  private timer: ReturnType<typeof setTimeout> | undefined;
  private turn = 0;

  constructor(server: Pick<TwinServer, 'url' | 'run' | 'sample' | 'runsOf'>, box: Box, changed: (s: WatchState) => void) {
    this.server = server;
    this.box = box;
    this.changed = changed;
  }

  private set(part: Partial<WatchState>) {
    this.state = { ...this.state, ...part };
    this.changed(this.state);
  }
  private keep(id: string | null, clock: 'live' | 'fast') {
    try {
      this.box.setItem(KEY, JSON.stringify({ url: this.server.url, id, clock } satisfies Kept));
    } catch { /* a browser that stores nothing: it lasts until the reload */ }
  }
  private forget() {
    try {
      this.box.removeItem(KEY);
    } catch { /* as above */ }
  }

  /** After a reload: go on with what was stored for this server. */
  restore() {
    let kept: Kept | null = null;
    try {
      kept = JSON.parse(this.box.getItem(KEY) || 'null') as Kept | null;
    } catch { /* not ours */ }
    if (!kept || kept.url !== this.server.url) return;
    if (kept.id) this.follow(kept.id, kept.clock);
    else this.lost(kept.clock);
  }
  /** Right before the request, so that a reload in the middle of it is noticed. */
  begin(clock: 'live' | 'fast') {
    this.close();
    this.keep(null, clock);
    this.set({ ...EMPTY, phase: 'starting', clock });
  }
  started(id: string) {
    this.follow(id, this.state.clock);
  }
  /** The server or the platform said no, so nothing runs. */
  refused() {
    this.close();
    this.forget();
    this.set(EMPTY);
  }
  /** Look for runs of this browser. Nothing is started and nothing is taken over by itself. */
  lost(clock = this.state.clock) {
    this.close();
    this.set({ ...EMPTY, phase: 'lost', clock });
    const turn = this.turn;
    const look = async () => {
      const found = await this.server.runsOf().catch(() => null);
      if (turn !== this.turn) return;
      if (found) this.set({ found });
      this.timer = setTimeout(look, 3000);
    };
    void look();
  }
  /** A person looked and says that nothing was started. */
  giveUp = () => this.refused();

  follow(id: string, clock = this.state.clock) {
    this.close();
    this.keep(id, clock);
    this.set({ ...EMPTY, phase: 'pending', id, clock });
    this.look();
  }
  /** Read now and not at the next turn. */
  look() {
    const { id } = this.state;
    if (!id) return;
    this.close();
    const turn = this.turn;
    const again = (ms: number) => { this.timer = setTimeout(() => void read(), ms); };
    const read = async () => {
      let run: Run;
      try {
        run = await this.server.run(id);
      } catch (e) {
        if (turn !== this.turn) return;
        if ((e as { status?: number }).status === 404) {
          this.forget();
          return this.set({ phase: 'gone', run: null, sample: null, stopping: false, error: '' });
        }
        const failed = this.state.failed + 1;
        this.set({ failed, error: (e as Error).message });
        return again(failed > 2 ? 5000 : 1000);
      }
      if (turn !== this.turn) return;
      const over = isOver(run);
      this.set({ phase: 'known', run, failed: 0, error: '', stopping: this.state.stopping && !over, ...(run.step_index !== this.state.run?.step_index ? { stepAt: Date.now() } : {}) });
      if (over) this.forget();
      const sample = await this.server.sample(id).catch(() => null); // the run is known without its values
      if (turn !== this.turn) return;
      if (sample) this.set({ sample });
      if (!over) again(1000);
    };
    void read();
  }
  /** Stop it, whether it was read before or not. The id stays until a read says that the run is over. */
  async stop(send: (id: string) => Promise<void>) {
    const { id } = this.state;
    if (!id) return;
    this.set({ stopping: true });
    try {
      await send(id);
    } catch (e) {
      if (this.state.id === id) this.set({ stopping: false });
      throw e;
    }
    if (this.state.id === id && !isOver(this.state.run)) this.look();
  }
  close() {
    this.turn++;
    clearTimeout(this.timer);
  }
}
