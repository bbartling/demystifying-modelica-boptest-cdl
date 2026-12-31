/** Types aligned with GET /api/config (Pydantic TwinProjectConfig). */

export type SimulationMode = 'energyplus_only' | 'modelica_only' | 'mixed';
export type AlgorithmHost = 'energyplus' | 'modelica' | 'iot_edge' | 'twin_host' | 'external_controller' | 'fmu_cosim';

export type AlgorithmRow = {
  role: string;
  runs_on?: AlgorithmHost | string;
  label: string;
  implementation: string;
  runtime_status?: string;
  status_label?: string;
  controller_id?: string;
};

export type TwinProjectBundle = {
  schema: string;
  model_revision: string;
  config: {
    simulation_mode: SimulationMode;
    handoff: { mode: string; writes_equipment: boolean; note?: string };
    building: {
      display_name: string;
      latitude?: number | null;
      longitude?: number | null;
      time_zone_hours?: number | null;
      idf_site_name?: string | null;
      idf_building_name?: string | null;
      site_display?: string;
    };
    weather?: {
      epw_file: string;
      epw_path?: string;
      station_label: string;
      latitude?: number | null;
      longitude?: number | null;
      time_zone_hours?: number | null;
      source?: string;
    };
    fmu_required: boolean;
    modelica_solver_available: boolean;
  };
  simulation_mode_status: { selected: SimulationMode; implemented_in_image: boolean; label: string };
  calibration: {
    matches_guideline14_baseline: boolean;
    score?: import('./identity').Score;
    active_sha256: string;
    baseline_sha256: string;
    applies_in_mode: string;
  };
  site_weather_mismatch: {
    kind: string;
    message: string;
    idf: Record<string, unknown>;
    epw: Record<string, unknown>;
  } | null;
  validation: { mode_configuration_ok: boolean; issues: { level: string; code: string; detail: string }[] };
  algorithms: AlgorithmRow[];
  /** Enriched building row (includes `site_display`); merge over `config.building` in the UI. */
  building?: TwinProjectBundle['config']['building'];
  location?: {
    site_source: 'idf' | 'epw';
    idf_site_placeholder: boolean;
    site_label: string;
    latitude?: number | null;
    longitude?: number | null;
    time_zone_hours?: number | null;
    weather_station?: {
      label: string;
      latitude?: number | null;
      longitude?: number | null;
      time_zone_hours?: number | null;
    } | null;
  };
};

export const RUNS_ON_LABEL: Record<string, string> = {
  energyplus: 'EnergyPlus (twin host)',
  modelica: 'Modelica solver',
  iot_edge: 'IoT edge application',
  twin_host: 'Twin host (client)',
  external_controller: 'External controller (HTTP client)',
  fmu_cosim: 'FMU co-simulation',
};

export const MODE_LABEL: Record<SimulationMode, string> = {
  energyplus_only: 'Whole building in EnergyPlus',
  modelica_only: 'Whole building in Modelica (separate worker)',
  mixed: 'EnergyPlus envelope + Modelica/FMU HVAC (FMU required)',
};

export const STATUS_CLASS: Record<string, string> = {
  active: 'status-active',
  available: 'status-avail',
  not_implemented: 'status-na',
  not_applicable: 'status-na',
};