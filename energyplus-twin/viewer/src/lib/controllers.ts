/**
 * Who runs the thermostat. The page treats both the same:
 *   - NfController: the Lesson 2 CDL thermostat in an edge hook, which reads and writes the twin server;
 *   - TwinHostController: direct twin API with EnergyPlus schedules + HTTP setpoint overrides.
 */
import { runHookOnce } from './nfHook';
import type { Setpoints } from './setpoints';
import { type Run, type Sample, TwinServer } from './twinServer';

export type Clock = 'live' | 'fast';
/** null: another building than the bundled house. Its own schedules control it, because these setpoints name points of the house. */
export type Command = { sp: Setpoints; fan: 'auto' | 'on' };
export type Check = { state: 'waiting' | 'pass' | 'fail'; text: string; passed: number; failed: number };
export type Decision = { runId: string | null; call: { heating: boolean; cooling: boolean } | null; check: Check | null; finished: boolean; published: boolean | null };

export type TwinHostControllerId = 'energyplus_builtin';

export interface Controller {
  readonly name: string;
  readonly controllerId: TwinHostControllerId | 'cdl_edge_hook';
  readonly label: string;
  readonly runsOn: string;
  /** Edge hook steps the fast clock itself; the server alone needs no help. */
  readonly drivesFastClock: boolean;
  start(clock: Clock, startAt: string, c: Command | null): Promise<Decision>;
  /** Fast clock: go on by a batch of minutes. */
  run(runId: string, c: Command | null): Promise<Decision>;
  /** Live clock: read, decide and write. Also used for a changed setpoint. */
  control(runId: string, clock: Clock, c: Command | null): Promise<Decision>;
  stop(runId: string | null): Promise<void>;
}

export const TWIN_HOST_CONTROLLERS: { id: TwinHostControllerId; label: string; runsOn: string }[] = [
  { id: 'energyplus_builtin', label: 'EnergyPlus built-in thermostat', runsOn: 'Twin host (schedules in IDF + API setpoints)' },
];

/** Simulated minutes in one hook call: short enough to take a new setpoint soon, long enough to hide its overhead. */
export const FAST_BATCH = 120;
const round = (x: number) => Math.round(x * 1000) / 1000;

type HookAnswer = { run_id: string | null; call: { heating: boolean; cooling: boolean }; check: Check; status: string; run: Run | null; publication?: { complete: boolean }; error?: string };

export class NfController implements Controller {
  readonly name = 'CDL';
  readonly controllerId = 'cdl_edge_hook' as const;
  readonly label = 'CDL (edge hook)';
  readonly runsOn = 'Edge device (Normal Framework hook)';
  readonly drivesFastClock = true;
  private readonly server: string;
  private readonly owner: string;
  constructor(server: string, owner: string) {
    this.server = server;
    this.owner = owner;
  }

  private async hook(args: Record<string, string | number | boolean>, takeover = false): Promise<Decision> {
    const out = await runHookOnce({ ...args, twin_url: this.server, owner: this.owner, ...(takeover ? { takeover: true } : {}) }, undefined, 'eplus-twin');
    const a = out.result as HookAnswer | undefined;
    // unanswered: the hook may have started a run all the same. So it may when it ended without a result, or when the twin server did not answer it
    if (!out.ok) throw Object.assign(new Error(a?.error || out.error || 'Normal Framework gave no answer'), out.unanswered || (!a && out.error !== 'refused') || /no answer|time/i.test(a?.error ?? '') ? { unanswered: true } : {});
    return { runId: a?.run_id ?? null, call: a?.call ?? null, check: a?.check ?? null, finished: a?.status === 'finished', published: a?.publication?.complete ?? null };
  }

  private settings = (c: Command | null) => {
    if (!c) throw new Error('This thermostat controls the bundled house only. Use the EnergyPlus built-in thermostat for another building.');
    return { heat_sp_c: round(c.sp.heat), cool_sp_c: round(c.sp.cool), fan: c.fan };
  };

  async start(clock: Clock, startAt: string, c: Command | null): Promise<Decision> {
    const args = { action: 'start', clock, start_at: startAt, ...this.settings(c) };
    try {
      return await this.hook(args);
    } catch (e) {
      if (!/another owner/.test(String(e)) || !confirm('Another browser runs the twin. Stop it and start yours?')) throw e;
      return this.hook(args, true);
    }
  }
  run = (runId: string, c: Command | null) => this.hook({ action: 'run', run_id: runId, clock: 'fast', steps: FAST_BATCH, ...this.settings(c) });
  control = (runId: string, clock: Clock, c: Command | null) => this.hook({ action: 'control', run_id: runId, clock, ...this.settings(c) });
  stop = async (runId: string | null) => void (await this.hook({ action: 'stop', ...(runId ? { run_id: runId } : {}) }));
}

export class TwinHostController implements Controller {
  readonly name = 'EnergyPlus';
  readonly runsOn: string;
  readonly controllerId: TwinHostControllerId;
  readonly label: string;
  readonly drivesFastClock = false;
  private readonly server: TwinServer;
  constructor(server: TwinServer, controllerId: TwinHostControllerId, label: string, runsOn: string) {
    this.server = server;
    this.controllerId = controllerId;
    this.label = label;
    this.runsOn = runsOn;
  }
  private inputs = (c: Command | null): Sample => (!c ? {} : { heating_setpoint_c: round(c.sp.heat), cooling_setpoint_c: round(c.sp.cool), fan_override: c.fan === 'on' ? 1 : null });
  private seen = (runId: string | null): Decision => ({ runId, call: null, check: null, finished: false, published: null });

  async start(clock: Clock, startAt: string, c: Command | null): Promise<Decision> {
    const run = await this.server.create({
      clock_mode: clock === 'live' ? 'realtime' : 'batch', duration_s: 86400, controller_id: this.controllerId,
      fan_mode: c?.fan ?? 'auto', inputs: this.inputs(c),
      ...(this.server.controlOwner ? { control_owner: this.server.controlOwner } : {}),
      config: { start_at: startAt, ...(clock === 'fast' ? { steps_per_second: 72 } : {}) },
    });
    return this.seen(run.run_id);
  }
  run = async (runId: string) => this.seen(runId);
  async control(runId: string, _clock: Clock, c: Command | null): Promise<Decision> {
    if (c) await this.server.write(runId, this.inputs(c));
    return this.seen(runId);
  }
  stop = async (runId: string | null) => {
    if (runId) await this.server.stop(runId);
  };
}

/** @deprecated use TwinHostController — kept for imports */
export const ServerController = TwinHostController;