# ─────────────────────────────────────────────────────────────────────────────
# routers/forecast.py — POST /forecast  and  POST /forecast/scenario
# ─────────────────────────────────────────────────────────────────────────────

from fastapi import APIRouter, Depends, HTTPException

from models.schemas import ForecastRequest, ForecastResponse, ScenarioRequest, ScenarioResponse
from services.forecast_service import ForecastService, get_forecast_service

router = APIRouter()


@router.post("", response_model=ForecastResponse, summary="Generate SMP forecast series")
async def post_forecast(
    request: ForecastRequest,
    service: ForecastService = Depends(get_forecast_service),
) -> ForecastResponse:
    """
    Generate a half-hourly (or aggregated) SMP forecast series for the requested horizon.

    **Horizons and display resolution:**
    | horizon | periods | resolution |
    |---------|---------|------------|
    | 1d      | 48      | 30-min     |
    | 7d      | 168     | 1-hour     |
    | 30d     | 30      | 1-day      |
    | 90d     | 90      | 1-day      |

    **Model selection:**
    - `auto`     — Azure ML endpoint if AZUREML_ENDPOINT_URL is set, else local baseline
    - `azureml`  — Azure ML endpoint (error if not configured)
    - `baseline` — always use local RandomForest bundles from ml/artifacts/

    **Market inputs** (optional — defaults are representative Malaysia NEM values):
    - `demand_mw`, `available_capacity_mw`, `gas_price_index`, `coal_price_index`,
      `oil_price_index`, `smp_lag_1`
    """
    try:
        return service.generate_forecast(request)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Forecast generation failed: {exc}")


@router.post("/scenario", response_model=ScenarioResponse, summary="Run what-if scenario")
async def post_scenario(
    request: ScenarioRequest,
    service: ForecastService = Depends(get_forecast_service),
) -> ScenarioResponse:
    """
    Run a what-if scenario forecast and compare it against the base forecast.

    Applies percentage adjustments to market inputs and returns:
    - `base`     — forecast using current market conditions
    - `scenario` — forecast with the requested adjustments applied
    - `delta`    — avg/max/min SMP change and period counts

    **Example scenario inputs:**
    ```json
    {
      "horizon": "1d",
      "demand_growth_pct": 5,
      "gas_price_change_pct": 15,
      "coal_price_change_pct": 0,
      "available_generation_change_pct": -3,
      "renewable_mix_change_pct": 10
    }
    ```
    """
    try:
        return service.run_scenario(request)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Scenario run failed: {exc}")
