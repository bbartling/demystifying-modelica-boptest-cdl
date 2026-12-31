/** Which readings may be put on the drawing. Readings and the model they belong to are kept together. */
import type { ModelName, ModelOfSignals } from './types';

export type Readings<S> = {
  model: ModelOfSignals | null;
  /** Readings of the model above. Every change of model empties them. */
  signals: S | null;
  /** Readings that named a model which has not been set yet. */
  held: { of: ModelName; signals: S } | null;
  /** Models that were set before. Readings that name one of them came too late. */
  past: ModelOfSignals[];
  /** Goes up when readings are dropped. The picture that shows them must go as well. */
  picture: number;
};

export const noReadings = <S>(): Readings<S> => ({ model: null, signals: null, held: null, past: [], picture: 0 });

/** A name without a revision stands for every publication of that version. */
const names = (of: ModelName, model: ModelOfSignals) => of.version_id === model.version_id && (of.revision == null || of.revision === model.revision);

const same = (a: ModelOfSignals, b: ModelOfSignals) => a.version_id === b.version_id && (a.revision ?? null) === (b.revision ?? null) && a.drawing.kind === b.drawing.kind;

export function withModel<S>(r: Readings<S>, model: ModelOfSignals | null): Readings<S> {
  model = model && { version_id: model.version_id, revision: model.revision, drawing: { ...model.drawing } }; // the page may change its object later
  if (model && r.model && same(model, r.model)) return { ...r, model };
  const past = r.model ? [...r.past.filter((m) => !same(m, r.model!)), r.model] : r.past;
  const arrived = !!model && !!r.held && names(r.held.of, model);
  return { model, signals: arrived ? r.held!.signals : null, held: arrived ? null : r.held, past, picture: r.picture + (r.signals === null ? 0 : 1) };
}

export function withSignals<S>(r: Readings<S>, signals: S, of?: ModelName | null): Readings<S> {
  if (!of || (r.model && names(of, r.model))) return { ...r, signals };
  if (r.past.some((m) => names(of, m))) return r;
  return { ...r, held: { of, signals } };
}

/** `ownDrawing`: the host page brought the drawing (`geometryUrl`) and answers for what it shows. */
export function shownOf<S>({ model, signals }: Readings<S>, ownDrawing: boolean): { signals: S | null; note: string } {
  if (ownDrawing) return { signals, note: '' };
  if (!model) return { signals: null, note: 'Drawing: Lesson 1 house. This page did not say which model is running, so no values are shown.' };
  if (model.drawing.kind !== 'bundled_house') return { signals: null, note: `Example drawing. The model ${model.version_id} is another building, so its values are not shown here.` };
  return { signals, note: '' };
}

/** Starts a load and returns how to give it up: what arrives after that is ignored. */
export function loadLatest<T>(load: () => Promise<T>, done: (value: T) => void, failed: (reason: string) => void): () => void {
  let wanted = true;
  load().then(
    (value) => { if (wanted) done(value); },
    (error) => { if (wanted) failed(error instanceof Error ? error.message : String(error)); },
  );
  return () => { wanted = false; };
}
