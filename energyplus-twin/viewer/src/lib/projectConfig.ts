/** Types aligned with GET /api/config (Pydantic TwinProjectConfig). */

export type SimulationMode = 'energyplus_only' | 'modelica_only' | 'mixed';
export type AlgorithmHost = 'energyplus' | 'modelica' | 'iot_edge' | 'external_controller' | 'fmu_cosim';

export type AlgorithmSlice = {
  role: string;
  runs_on: AlgorithmHost;
  label: string;
  implementation: string;
  required_for_mode?: SimulationMode[];
};

export type TwinProjectBundle = {
  schema: string;
  config: {
    simulation_mode: SimulationMode;
    handoff: { mode: string; writes_equipment: boolean; note?: string };
    building: {
      label: string;
      latitude?: number | null;
      longitude?: number | null;
      time_zone_hours?: number | null;
      elevation_m?: number | null;
      idf_site_name?: string | null;
    };
    weather?: {
      epw_file: string;
      station_label: string;
      latitude?: number | null;
      longitude?: number | null;
      time_zone_hours?: number | null;
    };
    algorithms: AlgorithmSlice[];
    fmu_required: boolean;
    modelica_solver_available: boolean;
  };
  site_weather_mismatch: {
    kind: string;
    message: string;
    idf: Record<string, unknown>;
    epw: Record<string, unknown>;
  } | null;
  validation: { ok: boolean; issues: { level: string; code: string; detail: string }[] };
};

export const RUNS_ON_LABEL: Record<AlgorithmHost, string> = {
  energyplus: 'EnergyPlus (twin host)',
  modelica: 'Modelica solver',
  iot_edge: 'IoT edge application',
  external_controller: 'External controller (HTTP client)',
  fmu_cosim: 'FMU co-simulation',
};

export const MODE_LABEL: Record<SimulationMode, string> = {
  energyplus_only: 'Whole building in EnergyPlus',
  modelica_only: 'Whole building in Modelica (separate worker)',
  mixed: 'EnergyPlus envelope + Modelica/FMU HVAC (FMU required)',
};