/** The files of the edge service that run anywhere, as the device runs them. CommonJS in a build, globals in a test. */
import * as thermostat from '../../../controller/thermostat_core.js';
import * as sequence from '../../../edge/sequence_core.js';
import * as fake from '../../../edge/fake_outputs.js';

import type { Slot } from './relay';

type Role = 'heat' | 'cool';
type PerRole<T> = Record<Role, T>;
export type Gate = { id: string; state: 'ok' | 'idle' | 'block'; code: string; text: string };
export type RelayRead = { name?: string; object?: string; device?: string; array?: Slot[]; slot?: number | null; present?: number | null; at?: number; problem?: string; code?: string; holding?: boolean };
type State = { on: PerRole<boolean>; memory: { heating: boolean; cooling: boolean } } & Record<string, unknown>;
type Seen = { state: State; call: PerRole<boolean>; want: PerRole<boolean>; steps: PerRole<Gate[]>; block: PerRole<Gate | null>; setpoints: { heat_c: number; cool_c: number; source: string } };
type Outputs = {
  kind: string; slot: number; writes: string[]; arrays: PerRole<Slot[]>;
  start(seconds: number): Promise<string | null>; write(id: string, role: Role): Promise<void>; clear(id: string, role: Role): Promise<void>; cancel(id: string): Promise<void>; read(role: Role): Promise<RelayRead>;
};
const pick = <T>(m: unknown, name: string): T => ((m as { default?: T }).default ?? (globalThis as unknown as Record<string, T>)[name]) as T;

export const Thermostat = pick<{ BAND_K: number; LIMITS_C: { low: number; high: number; gap: number } }>(thermostat, 'ThermostatCore');
export const Sequence = pick<{ fresh(): State; step(state: State, input: unknown, config: unknown): Seen; confirm(s: State, role: Role, on: boolean, now: number): State }>(sequence, 'SequenceCore');
export const FakeOutputs = pick<{ createFakeOutputs(o: { clock: { now(): number } }): Outputs }>(fake, 'FakeOutputs');
