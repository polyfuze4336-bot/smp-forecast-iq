# ─────────────────────────────────────────────────────────────────────────────
# routers/metrics.py — GET /metrics
# ─────────────────────────────────────────────────────────────────────────────

from fastapi import APIRouter, Depends, HTTPException

from models.schemas import HorizonMetrics, MetricsResponse
from services.model_service import ModelService, get_model_service

router = APIRouter()


@router.get("", response_model=MetricsResponse, summary="Model evaluation metrics")
async def get_metrics(
    model_svc: ModelService = Depends(get_model_service),
) -> MetricsResponse:
    """
    Return model evaluation metrics from `ml/artifacts/metrics.json`.

    Metrics are computed by `ml/train_baseline_model.py` on a held-out test set
    (the final 15% of the chronologically ordered training data).

    | Metric | Description |
    |--------|-------------|
    | MAE    | Mean Absolute Error (RM/MWh) |
    | RMSE   | Root Mean Squared Error (RM/MWh) |
    | MAPE   | Mean Absolute Percentage Error (%) |
    | R2     | Coefficient of determination |
    | DirAcc | Directional accuracy (% correct price movement direction) |
    """
    raw = model_svc.get_metrics()
    fi  = model_svc.get_feature_importance()

    if not raw:
        raise HTTPException(
            status_code=404,
            detail=(
                "metrics.json not found in ml/artifacts/. "
                "Run ml/train_baseline_model.py to generate it."
            ),
        )

    # Parse the metrics.json format produced by train_baseline_model.py
    # Top-level format: { "run": {...}, "horizons": { "1d": {...}, "7d": {...}, ... } }
    per_horizon: dict = raw.get("horizons", raw)  # fallback: raw itself if no "horizons" key
    horizon_metrics: list[HorizonMetrics] = []
    for horizon, splits in per_horizon.items():
        if not isinstance(splits, dict):
            continue
        split_info: dict = splits.get("split", {})
        # Use test split as the canonical reported metric
        for split_name in ("test", "val", "train"):
            m = splits.get(split_name, {})
            if not m:
                continue
            # n_samples lives in the split metadata, not in the metric dict
            n_key = f"{split_name}_rows"
            n_samples = int(split_info.get(n_key, m.get("n_samples", 0)))
            horizon_metrics.append(HorizonMetrics(
                horizon=horizon,
                split=split_name,
                mae=round(float(m.get("mae", 0)), 3),
                rmse=round(float(m.get("rmse", 0)), 3),
                mape_pct=round(float(m.get("mape", 0)), 3),
                r2=round(float(m.get("r2", 0)), 4),
                directional_accuracy_pct=round(
                    float(m.get("directional_accuracy", 0)) * 100, 1
                ),
                n_samples=n_samples,
            ))
            break  # only include the best (test) split per horizon

    artifacts_dir = str(model_svc._artifacts_dir)

    return MetricsResponse(
        backend=model_svc.get_backend("1d") if model_svc.available_horizons() else "unknown",
        horizons=horizon_metrics,
        top_drivers_by_horizon={
            h: fi.get(h, [])[:5] for h in model_svc.available_horizons()
        },
        artifacts_dir=artifacts_dir,
    )
