# â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
# schemas.py â€” Pydantic request/response models (Malaysia NEM SMP Forecast IQ)
# â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

from __future__ import annotations

from enum import Enum
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


# â”€â”€â”€ Enums â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

class HorizonEnum(str, Enum):
    H1D  = "1d"
    H7D  = "7d"
    H30D = "30d"
    H90D = "90d"


class ModelEnum(str, Enum):
    BASELINE = "baseline"
    AZUREML  = "azureml"
    AUTO     = "auto"


# â”€â”€â”€ Health â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

class HealthResponse(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    status: Literal["ok", "degraded", "error"]
    version: str
    mode: Literal["local", "azureml"]
    models_loaded: List[str]
    azure_openai_configured: bool
    azure_openai_mode: str
    timestamp: str


# â”€â”€â”€ Data Status â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

class DataSourceRecord(BaseModel):
    source: str
    name: str
    url: Optional[str] = None
    last_ingested: Optional[str] = None
    row_count: int = 0
    ingestion_mode: str = ""
    mode_description: str = ""
    data_quality_status: str = "unknown"
    warnings: List[str] = []
    error: Optional[str] = None


class DataStatusResponse(BaseModel):
    generated_at: Optional[str] = None
    date_range: Optional[Dict[str, str]] = None
    sources: List[DataSourceRecord] = []
    training_dataset: Optional[Dict[str, Any]] = None
    demo_mode: bool = True


# â”€â”€â”€ Forecast â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

class ForecastRequest(BaseModel):
    horizon: HorizonEnum = HorizonEnum.H1D
    model: ModelEnum = ModelEnum.AUTO
    start_timestamp: Optional[str] = Field(
        default=None,
        description=(
            "ISO-8601 start time for the forecast series. "
            "Defaults to the current MYT timestamp."
        ),
    )
    # Optional live market inputs
    demand_mw: Optional[float] = Field(default=None, gt=0)
    available_capacity_mw: Optional[float] = Field(default=None, gt=0)
    gas_price_index: Optional[float] = Field(default=None, gt=0)
    coal_price_index: Optional[float] = Field(default=None, gt=0)
    oil_price_index: Optional[float] = Field(default=None, gt=0)
    smp_lag_1: Optional[float] = Field(
        default=None,
        description="Most recent observed SMP (RM/MWh). Improves accuracy.",
    )


class ForecastPoint(BaseModel):
    timestamp: str
    period_index: int
    predicted_smp: float = Field(description="Predicted SMP (RM/MWh)")
    ci_lower: float = Field(description="10th-percentile lower bound (RM/MWh)")
    ci_upper: float = Field(description="90th-percentile upper bound (RM/MWh)")
    hour_of_day: int
    day_of_week: int
    is_peak: bool


class ForecastSummary(BaseModel):
    avg_smp: float
    min_smp: float
    max_smp: float
    peak_timestamp: str
    on_peak_avg: float
    off_peak_avg: float
    peak_premium_pct: float
    procurement_signal: Literal["BUY_NOW", "HEDGE_50", "SPOT_FAVORABLE", "WAIT"]


class ForecastResponse(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    horizon: str
    model_used: str
    model_version: str
    backend: str
    generated_at: str
    display_resolution: str
    display_periods: int
    series: List[ForecastPoint]
    summary: ForecastSummary
    top_drivers: List[Dict[str, Any]]
    ci_pct: str = "10-90"
    warnings: List[str] = []


# â”€â”€â”€ Scenario â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

class ScenarioRequest(BaseModel):
    horizon: HorizonEnum = HorizonEnum.H1D
    demand_growth_pct: float = Field(
        default=0.0, ge=-50, le=50,
        description="% change in electricity demand vs. base",
    )
    gas_price_change_pct: float = Field(
        default=0.0, ge=-80, le=200,
        description="% change in natural gas price index",
    )
    coal_price_change_pct: float = Field(
        default=0.0, ge=-80, le=200,
        description="% change in coal price index",
    )
    available_generation_change_pct: float = Field(
        default=0.0, ge=-50, le=50,
        description="% change in available generation capacity",
    )
    renewable_mix_change_pct: float = Field(
        default=0.0, ge=-30, le=30,
        description="% change in renewable energy share of generation mix",
    )
    # Optional current market baseline inputs
    demand_mw: Optional[float] = None
    available_capacity_mw: Optional[float] = None
    gas_price_index: Optional[float] = None
    coal_price_index: Optional[float] = None
    smp_lag_1: Optional[float] = None


class ScenarioDelta(BaseModel):
    avg_smp_delta: float = Field(description="Mean SMP change (RM/MWh)")
    avg_smp_delta_pct: float = Field(description="Mean SMP % change")
    max_smp_delta: float
    min_smp_delta: float
    periods_higher: int = Field(description="Number of periods where scenario SMP > base")
    periods_lower: int


class ScenarioResponse(BaseModel):
    horizon: str
    scenario_label: str
    base: ForecastResponse
    scenario: ForecastResponse
    delta: ScenarioDelta
    adjustments_applied: Dict[str, float]


# â”€â”€â”€ Explain â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

class ExplainRequest(BaseModel):
    forecast_result: Dict[str, Any] = Field(
        description="The forecast response object (from POST /forecast)"
    )
    question: str = Field(
        description="Natural language question about the forecast",
        min_length=5,
        max_length=500,
    )


class ExplainResponse(BaseModel):
    question: str
    explanation: str
    grounding_used: List[str]
    model: str
    azure_openai_mode: str
    generated_at: str
    warnings: List[str] = []


# â”€â”€â”€ Metrics â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

class HorizonMetrics(BaseModel):
    horizon: str
    split: str
    mae: float = Field(description="Mean Absolute Error (RM/MWh)")
    rmse: float = Field(description="Root Mean Squared Error (RM/MWh)")
    mape_pct: float = Field(description="Mean Absolute Percentage Error (%)")
    r2: float = Field(description="R-squared")
    directional_accuracy_pct: float
    n_samples: int


class MetricsResponse(BaseModel):
    generated_at: Optional[str] = None
    backend: str = "randomforest"
    horizons: List[HorizonMetrics] = []
    top_drivers_by_horizon: Dict[str, List[Dict[str, Any]]] = {}
    artifacts_dir: str = ""


# â”€â”€â”€ Demo Storyline â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

class DemoStep(BaseModel):
    id: str
    title: str
    description: str
    duration_minutes: float
    highlight: Optional[str] = None
    ui_action: Optional[str] = None
    api_call: Optional[str] = None


class DemoStorylineResponse(BaseModel):
    title: str
    audience: str
    total_duration_minutes: float
    steps: List[DemoStep]


# ─── AI Explainer ─────────────────────────────────────────────────────────────

class AiExplainRequest(BaseModel):
    explain_type: Literal[
        "executive_summary",
        "forecast_drivers",
        "scenario_impact",
        "risk_uncertainty",
        "next_action",
    ] = Field(description="Which of the five explanation types to generate")
    forecast_result: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Serialised ForecastResponse dict (from POST /forecast)",
    )
    scenario_result: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Serialised ScenarioResponse dict (from POST /forecast/scenario)",
    )
    market_inputs: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Raw market input values used for the forecast (demand_mw, gas_price_index, …)",
    )
    extra_question: Optional[str] = Field(
        default=None,
        min_length=3,
        max_length=400,
        description="Optional free-text question appended to the structured prompt",
    )


class AiExplainResponse(BaseModel):
    explain_type: str
    explanation: str
    confidence: Literal["HIGH", "MEDIUM", "LOW"]
    grounding_used: List[str]
    azure_openai_mode: str
    model: str
    generated_at: str
    warnings: List[str] = []


class AiFullBriefingResponse(BaseModel):
    executive_summary: AiExplainResponse
    forecast_drivers: AiExplainResponse
    scenario_impact: AiExplainResponse
    risk_uncertainty: AiExplainResponse
    next_action: AiExplainResponse
