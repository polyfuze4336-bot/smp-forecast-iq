# â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
# services/forecast_service.py â€” Forecast and scenario orchestration
#
# Delegates ML inference to ModelService. Handles:
#   - model selection (baseline | azureml | auto)
#   - series assembly and summary computation
#   - scenario adjustments and delta computation
#   - AML endpoint integration when configured
# â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

from __future__ import annotations

import logging
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any, Dict, List, Optional

import numpy as np

from config import get_settings, Settings
from models.schemas import (
    ForecastPoint,
    ForecastRequest,
    ForecastResponse,
    ForecastSummary,
    ScenarioDelta,
    ScenarioRequest,
    ScenarioResponse,
    HorizonEnum,
)
from services.model_service import HORIZON_CONFIG, ModelService, get_model_service

log = logging.getLogger(__name__)

_MYT = timezone.utc  # use UTC internally; timestamps are ISO-8601 with offset


# â”€â”€â”€ Summary helpers â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

def _procurement_signal(avg_smp: float, on_peak_avg: float) -> str:
    """
    Simple heuristic procurement recommendation for Malaysia NEM.
    Based on average SMP relative to typical baseline (~184 RM/MWh).
    """
    baseline = 184.0
    if avg_smp < baseline * 0.85:
        return "SPOT_FAVORABLE"
    if avg_smp < baseline:
        return "BUY_NOW"
    if avg_smp < baseline * 1.20:
        return "HEDGE_50"
    return "WAIT"


def _build_summary(series: List[ForecastPoint]) -> ForecastSummary:
    """Compute ForecastSummary statistics from a series of ForecastPoints."""
    prices   = [p.predicted_smp for p in series]
    avg_smp  = float(np.mean(prices))
    min_smp  = float(np.min(prices))
    max_smp  = float(np.max(prices))

    peak_pt  = max(series, key=lambda p: p.predicted_smp)
    on_peak  = [p.predicted_smp for p in series if p.is_peak]
    off_peak = [p.predicted_smp for p in series if not p.is_peak]

    on_avg   = float(np.mean(on_peak))  if on_peak  else avg_smp
    off_avg  = float(np.mean(off_peak)) if off_peak else avg_smp * 0.80
    premium  = round((on_avg - off_avg) / off_avg * 100, 1) if off_avg > 0 else 0.0

    return ForecastSummary(
        avg_smp=round(avg_smp, 2),
        min_smp=round(min_smp, 2),
        max_smp=round(max_smp, 2),
        peak_timestamp=peak_pt.timestamp,
        on_peak_avg=round(on_avg, 2),
        off_peak_avg=round(off_avg, 2),
        peak_premium_pct=premium,
        procurement_signal=_procurement_signal(avg_smp, on_avg),
    )


def _assemble_series(
    timestamps: List[datetime],
    y_pt: np.ndarray,
    y_lo: np.ndarray,
    y_hi: np.ndarray,
) -> List[ForecastPoint]:
    """Convert raw numpy arrays into a list of ForecastPoint objects."""
    points: List[ForecastPoint] = []
    for i, (ts, pt, lo, hi) in enumerate(zip(timestamps, y_pt, y_lo, y_hi)):
        h   = ts.hour
        dow = ts.weekday()
        is_peak = 8 <= h < 22 and dow < 5
        points.append(ForecastPoint(
            timestamp=ts.isoformat(),
            period_index=i,
            predicted_smp=round(float(pt), 2),
            ci_lower=round(float(lo), 2),
            ci_upper=round(float(hi), 2),
            hour_of_day=h,
            day_of_week=dow,
            is_peak=is_peak,
        ))
    return points


# â”€â”€â”€ Forecast service â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

class ForecastService:
    """Orchestrates SMP forecast series generation and scenario analysis."""

    def __init__(self, model_service: ModelService, settings: Settings) -> None:
        self._model = model_service
        self._settings = settings

    # â”€â”€â”€ /forecast â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

    def generate_forecast(self, request: ForecastRequest) -> ForecastResponse:
        """
        Generate a time-series SMP forecast.

        model = "auto"     â†’ AML endpoint if configured, else local bundles
        model = "azureml"  â†’ AML endpoint (errors if not configured)
        model = "baseline" â†’ always use local bundles
        """
        horizon   = request.horizon.value
        model_sel = request.model.value
        warnings: List[str] = []

        # Resolve start timestamp (default: now MYT)
        if request.start_timestamp:
            try:
                start_ts = datetime.fromisoformat(request.start_timestamp)
                if start_ts.tzinfo is None:
                    start_ts = start_ts.replace(tzinfo=timezone.utc)
            except ValueError:
                log.warning("Invalid start_timestamp '%s', using now.", request.start_timestamp)
                start_ts = datetime.now(tz=timezone.utc)
                warnings.append(f"Invalid start_timestamp; using current time.")
        else:
            start_ts = datetime.now(tz=timezone.utc)

        # Build market inputs dict from request (None values â†’ model defaults)
        inputs: Dict[str, Any] = {}
        for field in ("demand_mw", "available_capacity_mw", "gas_price_index",
                      "coal_price_index", "oil_price_index", "smp_lag_1"):
            v = getattr(request, field, None)
            if v is not None:
                inputs[field] = v

        # Determine actual model to use
        aml_url = self._settings.azureml_endpoint_url
        aml_key = self._settings.azureml_endpoint_key

        use_azureml = False
        if model_sel == "azureml":
            if not aml_url:
                raise ValueError(
                    "model='azureml' requested but AZUREML_ENDPOINT_URL is not set. "
                    "Deploy first with ml/deploy_model_endpoint.py or use model='baseline'."
                )
            use_azureml = True
        elif model_sel == "auto" and aml_url:
            use_azureml = True

        model_name = f"smp-forecast-automl-{horizon}"
        backend    = self._model.get_backend(horizon)

        if use_azureml:
            try:
                aml_result = self._model.call_azureml_endpoint(
                    aml_url, aml_key,
                    {"horizon": horizon, **inputs},
                )
                # AML returns a single-point prediction; scale local series to it
                aml_pt = float(aml_result.get("predicted_smp", 0))
                timestamps, y_pt, y_lo, y_hi, backend = self._model.predict_series(
                    horizon, start_ts, inputs
                )
                if aml_pt > 0 and len(y_pt) > 0:
                    scale = aml_pt / max(y_pt[0], 1.0)
                    y_pt  = np.clip(y_pt * scale, 0, 1800)
                    y_lo  = np.clip(y_lo * scale, 0, y_pt)
                    y_hi  = np.clip(y_hi * scale, y_pt, 1800)
                model_name    = aml_result.get("model_name", model_name)
                model_version = str(aml_result.get("model_version", "1"))
                warnings.append("Forecast anchored to Azure ML endpoint prediction.")
            except Exception as exc:
                log.warning("AML endpoint call failed (%s) â€” falling back to local.", exc)
                timestamps, y_pt, y_lo, y_hi, backend = self._model.predict_series(
                    horizon, start_ts, inputs
                )
                model_version = "local"
                warnings.append(f"AML endpoint unreachable ({exc}); using local model.")
        else:
            timestamps, y_pt, y_lo, y_hi, backend = self._model.predict_series(
                horizon, start_ts, inputs
            )
            model_version = "local"

        series  = _assemble_series(timestamps, y_pt, y_lo, y_hi)
        summary = _build_summary(series)
        cfg     = HORIZON_CONFIG[horizon]

        return ForecastResponse(
            horizon=horizon,
            model_used=model_name,
            model_version=model_version,
            backend=backend,
            generated_at=datetime.now(tz=timezone.utc).isoformat(),
            display_resolution=cfg["resolution"],
            display_periods=cfg["display_periods"],
            series=series,
            summary=summary,
            top_drivers=self._model.get_top_drivers(horizon),
            ci_pct="10-90",
            warnings=warnings,
        )

    # â”€â”€â”€ /forecast/scenario â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

    def run_scenario(self, request: ScenarioRequest) -> ScenarioResponse:
        """
        Generate a base forecast and a scenario forecast, then compute the delta.
        Scenario adjustments are percentage multipliers on the market inputs.
        """
        horizon = request.horizon.value

        # Build base inputs from optional request fields
        base_inputs: Dict[str, Any] = {}
        for field in ("demand_mw", "available_capacity_mw",
                      "gas_price_index", "coal_price_index", "smp_lag_1"):
            v = getattr(request, field, None)
            if v is not None:
                base_inputs[field] = v

        # Build scenario inputs by applying percentage adjustments
        adj_inputs = dict(base_inputs)
        adjustments: Dict[str, float] = {}
        start_ts = datetime.now(tz=timezone.utc)

        def _scale(key: str, default: float, pct: float) -> None:
            if pct != 0.0:
                current = float(adj_inputs.get(key, default))
                adj_inputs[key] = current * (1 + pct / 100)
                adjustments[f"{key}_change_pct"] = pct

        _scale("demand_mw",             16000, request.demand_growth_pct)
        _scale("available_capacity_mw", 21600, request.available_generation_change_pct)
        _scale("gas_price_index",       100,   request.gas_price_change_pct)
        _scale("coal_price_index",      100,   request.coal_price_change_pct)

        # Renewable mix change: adjust solar + hydro generation proportionally
        if request.renewable_mix_change_pct != 0:
            base_solar = float(adj_inputs.get("solar_generation_mw",
                                               adj_inputs.get("demand_mw", 16000) * 0.05))
            adj_inputs["solar_generation_mw"] = base_solar * (
                1 + request.renewable_mix_change_pct / 100
            )
            adjustments["renewable_mix_change_pct"] = request.renewable_mix_change_pct

        # Generate base and scenario series
        base_ts, base_pt, base_lo, base_hi, backend = self._model.predict_series(
            horizon, start_ts, base_inputs
        )
        scen_ts, scen_pt, scen_lo, scen_hi, _        = self._model.predict_series(
            horizon, start_ts, adj_inputs
        )

        base_series  = _assemble_series(base_ts, base_pt, base_lo, base_hi)
        scen_series  = _assemble_series(scen_ts, scen_pt, scen_lo, scen_hi)
        base_summary = _build_summary(base_series)
        scen_summary = _build_summary(scen_series)
        cfg          = HORIZON_CONFIG[horizon]
        model_name   = f"smp-forecast-automl-{horizon}"

        base_forecast = ForecastResponse(
            horizon=horizon, model_used=model_name, model_version="local",
            backend=backend,
            generated_at=datetime.now(tz=timezone.utc).isoformat(),
            display_resolution=cfg["resolution"],
            display_periods=cfg["display_periods"],
            series=base_series, summary=base_summary,
            top_drivers=self._model.get_top_drivers(horizon),
        )
        scen_forecast = ForecastResponse(
            horizon=horizon, model_used=model_name, model_version="local",
            backend=backend,
            generated_at=datetime.now(tz=timezone.utc).isoformat(),
            display_resolution=cfg["resolution"],
            display_periods=cfg["display_periods"],
            series=scen_series, summary=scen_summary,
            top_drivers=self._model.get_top_drivers(horizon),
        )

        # Delta statistics
        deltas      = scen_pt - base_pt
        avg_delta   = float(np.mean(deltas))
        avg_base    = base_summary.avg_smp
        delta_pct   = round((avg_delta / avg_base) * 100, 1) if avg_base else 0.0
        n_higher    = int(np.sum(scen_pt > base_pt))
        n_lower     = int(np.sum(scen_pt < base_pt))

        # Scenario label
        label_parts = []
        if request.demand_growth_pct:
            label_parts.append(f"demand {request.demand_growth_pct:+.0f}%")
        if request.gas_price_change_pct:
            label_parts.append(f"gas {request.gas_price_change_pct:+.0f}%")
        if request.coal_price_change_pct:
            label_parts.append(f"coal {request.coal_price_change_pct:+.0f}%")
        if request.available_generation_change_pct:
            label_parts.append(f"capacity {request.available_generation_change_pct:+.0f}%")
        if request.renewable_mix_change_pct:
            label_parts.append(f"renewables {request.renewable_mix_change_pct:+.0f}%")
        scenario_label = "Scenario: " + (", ".join(label_parts) or "no changes")

        return ScenarioResponse(
            horizon=horizon,
            scenario_label=scenario_label,
            base=base_forecast,
            scenario=scen_forecast,
            delta=ScenarioDelta(
                avg_smp_delta=round(avg_delta, 2),
                avg_smp_delta_pct=delta_pct,
                max_smp_delta=round(float(np.max(deltas)), 2),
                min_smp_delta=round(float(np.min(deltas)), 2),
                periods_higher=n_higher,
                periods_lower=n_lower,
            ),
            adjustments_applied=adjustments,
        )


# â”€â”€â”€ Dependency injection â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

@lru_cache
def get_forecast_service() -> ForecastService:
    return ForecastService(get_model_service(), get_settings())
