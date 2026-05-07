// ─────────────────────────────────────────────────────────────────────────────
// API Types — SMP Forecast IQ  (Malaysia NEM)
// ─────────────────────────────────────────────────────────────────────────────

// ─── Health ──────────────────────────────────────────────────────────────────

export interface HealthResponse {
  status: "ok" | "degraded" | "error";
  version: string;
  mode: string;
  models_loaded: string[];
  azure_openai_configured: boolean;
  azure_openai_mode: string;
  timestamp: string;
}

// ─── Data Status ──────────────────────────────────────────────────────────────

export interface DataSource {
  name: string;
  ingestion_mode: string;         // "L"=live, "C"=synthetic/cached
  mode_description: string;
  data_quality_status: string;    // "ok" | "stale" | "error" | "warning"
  last_ingested: string | null;
  row_count: number;
  warnings: string[];
}

export interface DataStatusResponse {
  generated_at: string;
  demo_mode: boolean;
  sources: DataSource[];
  training_dataset: {
    row_count: number;
    date_range: { start: string; end: string };
    feature_count: number;
  };
  data_summary: {
    avg_smp_rm_per_mwh: number;
    max_smp_rm_per_mwh: number;
    smp_std_dev: number;
    on_peak_avg: number;
    off_peak_avg: number;
    peak_premium_pct: number;
  };
}

// ─── Forecast ─────────────────────────────────────────────────────────────────

export type HorizonEnum = "1d" | "7d" | "30d" | "90d";
export type ModelEnum = "baseline" | "azureml" | "auto";
export type ProcurementSignal = "SPOT_FAVORABLE" | "BUY_NOW" | "HEDGE_50" | "WAIT";
export type ConfidenceLevel = "HIGH" | "MEDIUM" | "LOW";

export interface ForecastSeries {
  timestamp: string;
  smp_rm_per_mwh: number;
  lower_95: number;
  upper_95: number;
  is_peak_hour?: boolean;
  period_label?: string;
}

export interface ForecastSummary {
  avg_smp: number;
  min_smp: number;
  max_smp: number;
  peak_timestamp: string | null;
  on_peak_avg: number;
  off_peak_avg: number;
  peak_premium_pct: number;
  procurement_signal: ProcurementSignal;
}

export interface TopDriver {
  feature: string;
  importance: number;
  description?: string;
}

export interface ForecastRequest {
  horizon: HorizonEnum;
  model: ModelEnum;
  demand_mw?: number;
  available_capacity_mw?: number;
  gas_price_index?: number;
  coal_price_index?: number;
  oil_price_index?: number;
  smp_lag_1?: number;
}

export interface ForecastResponse {
  horizon: HorizonEnum;
  model_used: ModelEnum;
  model_version: string;
  backend: string;
  generated_at: string;
  display_resolution: string;
  display_periods: number;
  series: ForecastSeries[];
  summary: ForecastSummary;
  top_drivers: TopDriver[];
  ci_pct: number;
  warnings: string[];
}

// ─── Scenario ─────────────────────────────────────────────────────────────────

export interface ScenarioRequest {
  horizon: HorizonEnum;
  demand_growth_pct?: number;
  gas_price_change_pct?: number;
  coal_price_change_pct?: number;
  available_generation_change_pct?: number;
  renewable_mix_change_pct?: number;
}

export interface ScenarioDelta {
  avg_smp_delta: number;
  avg_smp_delta_pct: number;
  max_smp_delta: number;
  periods_higher: number;
  periods_lower: number;
}

export interface ScenarioResponse {
  horizon: HorizonEnum;
  scenario_label: string;
  adjustments_applied: Record<string, number>;
  base: ForecastResponse;
  scenario: ForecastResponse;
  delta: ScenarioDelta;
}

// ─── Explainability ───────────────────────────────────────────────────────────

export interface ExplainRequest {
  forecast_result: Record<string, unknown>;
  question: string;
}

export interface ExplainResponse {
  question: string;
  explanation: string;
  grounding_used: string[];
  model: string;
  azure_openai_mode: string;
  generated_at: string;
  warnings: string[];
}

export type ExplainType =
  | "executive_summary"
  | "forecast_drivers"
  | "scenario_impact"
  | "risk_uncertainty"
  | "next_action";

export interface AiExplainRequest {
  explain_type: ExplainType;
  forecast_result?: Record<string, unknown>;
  scenario_result?: Record<string, unknown>;
  market_inputs?: Record<string, number>;
  extra_question?: string;
}

export interface AiExplainResponse {
  explain_type: string;
  explanation: string;
  confidence: ConfidenceLevel;
  grounding_used: string[];
  azure_openai_mode: string;
  model: string;
  generated_at: string;
  warnings: string[];
}

// ─── Metrics ──────────────────────────────────────────────────────────────────

export interface HorizonMetrics {
  horizon: string;
  split: string;
  mae: number;
  rmse: number;
  mape_pct: number;
  r2: number;
  directional_accuracy_pct: number;
  n_samples: number;
}

export interface MetricsResponse {
  generated_at: string | null;
  backend: string;
  horizons: HorizonMetrics[];
  top_drivers_by_horizon: Record<string, TopDriver[]>;
  artifacts_dir: string;
}

// ─── Demo ─────────────────────────────────────────────────────────────────────

export interface DemoStep {
  id: string;
  title: string;
  description: string;
  duration_minutes: number;
  highlight?: string;
  ui_action?: string;
  api_call?: string;
}

export interface DemoStorylineResponse {
  title: string;
  audience: string;
  total_duration_minutes: number;
  steps: DemoStep[];
}

// ─── Horizon display helpers ──────────────────────────────────────────────────

export const HORIZON_OPTIONS: { value: HorizonEnum; label: string; hours: number }[] = [
  { value: "1d", label: "1 Day", hours: 24 },
  { value: "7d", label: "7 Days", hours: 168 },
  { value: "30d", label: "30 Days", hours: 720 },
  { value: "90d", label: "90 Days", hours: 2160 },
];

export const MODEL_OPTIONS: { value: ModelEnum; label: string }[] = [
  { value: "auto", label: "Auto" },
  { value: "baseline", label: "Baseline RF" },
  { value: "azureml", label: "Azure ML" },
];

