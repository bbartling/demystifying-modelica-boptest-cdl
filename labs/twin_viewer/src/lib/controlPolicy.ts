import type { TwinHostControllerId } from './controllers';
import { isActive, type Run } from './twinServer';

/** Who may command the twin. Matches server `controller_id` where applicable. */
export type ControlSourceId =
  | 'energyplus_builtin'
  | 'cdl_python'
  | 'cdl_edge_hook'
  | 'bacnet_mirror'
  | 'api_external';

export type ControlPolicy = {
  source: ControlSourceId;
  label: string;
  runsOn: string;
  /** This page may change setpoints and fan for the active run. */
  mayWriteInputs: boolean;
  /** Explain why controls are read-only, if any. */
  lockReason: string | null;
};

const LABELS: Record<ControlSourceId, { label: string; runsOn: string }> = {
  energyplus_builtin: { label: 'Built-in thermostat', runsOn: 'Twin host' },
  cdl_python: { label: 'CDL on twin host', runsOn: 'Twin host' },
  cdl_edge_hook: { label: 'CDL on edge', runsOn: 'Edge device' },
  bacnet_mirror: { label: 'Building network (read-only here)', runsOn: 'Field BAS' },
  api_external: { label: 'External API client', runsOn: 'Another client' },
};

export function pageControlSource(onNf: boolean, hostId: TwinHostControllerId, basMirror: boolean): ControlSourceId {
  if (basMirror) return 'bacnet_mirror';
  if (onNf) return 'cdl_edge_hook';
  return hostId === 'cdl_python' ? 'cdl_python' : 'energyplus_builtin';
}

/** Resolve whether this browser session may send setpoints without fighting another controller. */
export function resolveControlPolicy(
  pageSource: ControlSourceId,
  run: Run | null,
  staleDecision: boolean,
): ControlPolicy {
  const meta = LABELS[pageSource];
  if (pageSource === 'bacnet_mirror') {
    return { source: pageSource, ...meta, mayWriteInputs: false, lockReason: 'Setpoints and fan follow the building network. This page only mirrors them into the twin when configured.' };
  }
  if (!run || !isActive(run)) {
    return { source: pageSource, ...meta, mayWriteInputs: true, lockReason: null };
  }
  const runId = (run.controller_id || 'energyplus_builtin') as ControlSourceId;
  if (runId !== pageSource && runId !== 'energyplus_builtin' && pageSource !== runId) {
    return {
      source: runId,
      ...LABELS[runId in LABELS ? runId : 'api_external'],
      mayWriteInputs: false,
      lockReason: `Run uses controller ${run.controller?.label || runId}. Stop it or match that source before sending new commands from this page.`,
    };
  }
  if (staleDecision && pageSource === 'cdl_edge_hook') {
    return { source: pageSource, ...meta, mayWriteInputs: false, lockReason: 'CDL decision is stale. Relays stay safe; press Play or refresh the run.' };
  }
  return { source: pageSource, ...meta, mayWriteInputs: true, lockReason: null };
}

export const CONTROL_SOURCES_DOC: { id: ControlSourceId; summary: string }[] = [
  { id: 'energyplus_builtin', summary: 'EnergyPlus schedules plus API setpoint actuators on the twin host.' },
  { id: 'cdl_python', summary: 'Lesson 2 CDL stepped inside the twin server process.' },
  { id: 'cdl_edge_hook', summary: 'CDL on an edge device; the hook calls the twin HTTP API (works against a remote twin URL).' },
  { id: 'bacnet_mirror', summary: 'Field BAS owns outputs; the page reads BACnet for comparison and does not write setpoints.' },
  { id: 'api_external', summary: 'External-clock client (script, FMU sidecar) owns /advance; browser is view-only while that run is active.' },
];