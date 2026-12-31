/** Which building the server simulates, what its calibration score is worth, and which view may show it. */

export type InputState = 'same' | 'changed' | 'different' | 'unknown';
export type Score = {
  status: 'reference' | 'verified' | 'claimed' | 'not_reproduced' | 'changed' | 'unknown' | 'none';
  label: string; applies: boolean | null; reason: string; scope: string; text_matches_reference: boolean;
  inputs: Record<string, InputState>; changed_inputs: string[]; unknown_inputs: string[]; decided?: string;
  evidence?: null | { kind: string; import_id?: string; verified?: null | { nmbe_pct: number; cvrmse_pct: number; limits?: { nmbe_pct: number; cvrmse_pct: number }; fuel: string; checked_at: string; caveats?: string[] } };
};
export type Identity = {
  selector: string; kind: string; sha256: string; version_id: string; revision: number | null; weather_sha256: string | null; weather_note: string; ambiguous: boolean;
  drawing: { kind: 'bundled_house' | null; zones: string[]; reason: string }; score: Score;
};

/**
 * house: the drawing is this building, so values may be put on it. equipment: another building, shown as a list.
 * example: the server does not say which building it has. The house is then drawn as an example and carries no values.
 */
export type View = 'waiting' | 'house' | 'equipment' | 'example';
export function viewOf(identity: Identity | null, failed: boolean): View {
  if (identity) return identity.drawing.kind === 'bundled_house' ? 'house' : 'equipment';
  return failed ? 'example' : 'waiting';
}

/** Values of a run belong on the screen only while the same model is shown. */
export const sameModel = (runSha: string | null | undefined, identity: Identity | null) => !!identity && !!runSha && runSha === identity.sha256;

export function toneOf(score: Score | null | undefined): 'ok' | 'warn' | 'bad' {
  if (!score) return 'warn';
  return score.applies === true ? 'ok' : score.status === 'not_reproduced' ? 'bad' : 'warn';
}
