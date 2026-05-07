"""
evaluate_model.py — Comprehensive model evaluation for SMP forecasting

Evaluates a trained model against holdout test data and produces:
- Standard regression metrics (MAE, RMSE, MAPE, R²)
- Hour-of-day accuracy breakdown
- Peak vs off-peak performance comparison
- Prediction interval calibration (coverage check)
- Price spike detection accuracy
- Residual analysis plots (requires matplotlib)

Saves evaluation results to model_artifacts/evaluation_<timestamp>.json

Usage:
    python evaluate_model.py --model model_artifacts/baseline_model.joblib --data sample-data/features_ercot.parquet
"""

import argparse
import json
import logging
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
import joblib
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger(__name__)

TARGET_COL = "smp_price"
OUTPUT_DIR = Path(__file__).parent.parent / "model_artifacts"

# ─── Metrics ──────────────────────────────────────────────────────────────────

def compute_metrics(y_true: np.ndarray, y_pred: np.ndarray, label: str = "") -> dict:
    mae = mean_absolute_error(y_true, y_pred)
    rmse = np.sqrt(mean_squared_error(y_true, y_pred))
    mape = np.mean(np.abs((y_true - y_pred) / np.maximum(np.abs(y_true), 1e-6))) * 100
    r2 = r2_score(y_true, y_pred)
    bias = np.mean(y_pred - y_true)  # positive = overprediction

    metrics = {
        "mae": round(float(mae), 4),
        "rmse": round(float(rmse), 4),
        "mape": round(float(mape), 4),
        "r2": round(float(r2), 4),
        "bias": round(float(bias), 4),
        "n_samples": int(len(y_true)),
    }
    if label:
        log.info(f"[{label}] MAE={mae:.2f} RMSE={rmse:.2f} MAPE={mape:.1f}% R²={r2:.3f}")
    return metrics


# ─── Per-Hour Breakdown ───────────────────────────────────────────────────────

def evaluate_by_hour(y_true: np.ndarray, y_pred: np.ndarray, hours: np.ndarray) -> list[dict]:
    """Evaluate accuracy for each hour of day (0–23)."""
    results = []
    for h in range(24):
        mask = hours == h
        if mask.sum() < 10:
            continue
        m = compute_metrics(y_true[mask], y_pred[mask])
        m["hour"] = h
        results.append(m)
    return results


# ─── Peak vs Off-Peak ─────────────────────────────────────────────────────────

def evaluate_peak_segments(y_true: np.ndarray, y_pred: np.ndarray, hours: np.ndarray) -> dict:
    """Evaluate accuracy for peak (6–22) vs off-peak (23–5) hours."""
    peak_mask = (hours >= 6) & (hours <= 22)
    return {
        "on_peak": compute_metrics(y_true[peak_mask], y_pred[peak_mask], "on-peak"),
        "off_peak": compute_metrics(y_true[~peak_mask], y_pred[~peak_mask], "off-peak"),
    }


# ─── Spike Detection ──────────────────────────────────────────────────────────

def evaluate_spike_detection(
    y_true: np.ndarray,
    y_pred: np.ndarray,
    spike_threshold: float = 100.0,
) -> dict:
    """
    Evaluate how well the model identifies high-price spike events.

    A "spike" is defined as any hour where actual SMP > spike_threshold.
    We check whether the model also predicted > spike_threshold (detection rate).

    TODO: Use a proper precision/recall framework with configurable thresholds
    """
    spike_mask = y_true > spike_threshold
    n_spikes = spike_mask.sum()

    if n_spikes == 0:
        return {"n_spikes": 0, "detection_rate": None}

    detected = ((y_pred > spike_threshold) & spike_mask).sum()
    false_alarms = ((y_pred > spike_threshold) & ~spike_mask).sum()

    return {
        "n_spikes": int(n_spikes),
        "spike_threshold": spike_threshold,
        "detection_rate": round(float(detected / n_spikes), 3),
        "false_alarm_rate": round(float(false_alarms / max(1, (~spike_mask).sum())), 3),
        "spike_mae": round(float(mean_absolute_error(y_true[spike_mask], y_pred[spike_mask])), 2),
    }


# ─── Interval Calibration ─────────────────────────────────────────────────────

def evaluate_interval_calibration(
    y_true: np.ndarray,
    y_pred: np.ndarray,
    coverage_target: float = 0.90,
    interval_pct: float = 0.15,
) -> dict:
    """
    Check whether the ±interval_pct confidence band achieves the target coverage.

    If coverage < target, the intervals are too narrow (overconfident).
    """
    lower = y_pred * (1 - interval_pct)
    upper = y_pred * (1 + interval_pct)
    covered = ((y_true >= lower) & (y_true <= upper)).mean()

    return {
        "target_coverage": coverage_target,
        "actual_coverage": round(float(covered), 3),
        "calibrated": bool(covered >= coverage_target),
    }


# ─── Full Evaluation Pipeline ─────────────────────────────────────────────────

def run_evaluation(model_path: Path, data_path: Path) -> dict:
    log.info(f"Loading model from {model_path}")
    model = joblib.load(model_path)

    log.info(f"Loading evaluation data from {data_path}")
    df = pd.read_parquet(data_path) if data_path.suffix == ".parquet" else pd.read_csv(data_path)

    feature_cols = [c for c in df.columns if c not in [TARGET_COL, "timestamp", "region"]]

    # Use last 15% as test set (matches training script)
    test_df = df.iloc[int(len(df) * 0.85):]
    X_test = test_df[feature_cols]
    y_test = test_df[TARGET_COL].values
    hours = test_df["hour_of_day"].values if "hour_of_day" in test_df else np.zeros(len(test_df))

    log.info(f"Evaluating on {len(X_test):,} test samples...")
    y_pred = model.predict(X_test)

    results = {
        "evaluated_at": datetime.utcnow().isoformat(),
        "model_path": str(model_path),
        "n_test_samples": len(y_test),
        "overall": compute_metrics(y_test, y_pred, "overall"),
        "by_hour": evaluate_by_hour(y_test, y_pred, hours),
        "segments": evaluate_peak_segments(y_test, y_pred, hours),
        "spike_detection": evaluate_spike_detection(y_test, y_pred),
        "interval_calibration": evaluate_interval_calibration(y_test, y_pred),
    }

    # TODO: Generate residual plots and save to evaluation_plots/
    # TODO: Upload evaluation results to Azure ML experiment as metrics
    # TODO: Compare against previous model version (champion/challenger)

    return results


# ─── CLI Entry ────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="Evaluate SMP forecasting model")
    parser.add_argument("--model", default="model_artifacts/baseline_model.joblib")
    parser.add_argument("--data", default="sample-data/features_ercot.parquet")
    args = parser.parse_args()

    model_path = Path(args.model)
    data_path = Path(args.data)

    if not model_path.exists():
        log.error(f"Model not found: {model_path}. Run train_baseline_model.py first.")
        return
    if not data_path.exists():
        log.error(f"Data not found: {data_path}. Run feature_engineering.py first.")
        return

    results = run_evaluation(model_path, data_path)

    # Save results
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    output_path = OUTPUT_DIR / f"evaluation_{datetime.utcnow().strftime('%Y%m%d_%H%M')}.json"
    with open(output_path, "w") as f:
        json.dump(results, f, indent=2, default=str)

    log.info(f"Evaluation results saved to {output_path}")
    log.info(
        f"Summary — MAE: ${results['overall']['mae']}/MWh | "
        f"MAPE: {results['overall']['mape']}% | R²: {results['overall']['r2']}"
    )


if __name__ == "__main__":
    main()
