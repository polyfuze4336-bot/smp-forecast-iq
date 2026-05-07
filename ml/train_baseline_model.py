"""
train_baseline_model.py — Multi-horizon SMP baseline model training

Trains four separate forecasting models (day-ahead, 7-day, 30-day, 90-day) using
the best available gradient-boosting library in priority order:
  LightGBM (preferred) → XGBoost → RandomForestRegressor (fallback)

Confidence intervals:
  LightGBM / XGBoost : dedicated quantile regression models (q=0.10, q=0.90)
  RandomForest        : percentile of individual tree predictions (no extra model)

Artifacts saved to ml/artifacts/:
  model_{horizon}.joblib       — compressed pickle of the model bundle
  metrics.json                 — MAE, RMSE, MAPE, R², directional accuracy per horizon
  feature_importance.json      — top-30 feature importances per horizon
  sample_forecast.json         — 96-period test-set predictions with CI bounds

Usage:
  python ml/train_baseline_model.py
  python ml/train_baseline_model.py --input data/curated/smp_training_dataset.parquet
  python ml/train_baseline_model.py --horizons 1d 7d
  python ml/train_baseline_model.py --train-frac 0.75 --verbose
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import joblib
import numpy as np
import pandas as pd
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger(__name__)

PROJECT_ROOT  = Path(__file__).parent.parent
ARTIFACTS_DIR = PROJECT_ROOT / "ml" / "artifacts"
DEFAULT_INPUT = PROJECT_ROOT / "data" / "curated" / "smp_training_dataset.parquet"

TARGET = "smp_rm_per_mwh"

# Maps short horizon key → target column name (from feature_engineering.py)
HORIZON_MAP: Dict[str, str] = {
    "1d":  "horizon_1d",
    "7d":  "horizon_7d",
    "30d": "horizon_30d",
    "90d": "horizon_90d",
}

# Feature columns produced by feature_engineering.py
FEATURE_COLUMNS: List[str] = [
    "smp_lag_1", "smp_lag_24", "smp_lag_48", "smp_lag_168",
    "demand_lag_1", "demand_lag_24",
    "smp_roll_avg_24p", "smp_roll_avg_7d",
    "smp_roll_std_24p", "smp_roll_std_7d",
    "demand_roll_avg_24p", "demand_roll_avg_7d",
    "demand_supply_gap", "reserve_margin",
    "gas_mix_pct", "coal_mix_pct", "renewable_mix_pct",
    "coal_price_index", "gas_price_index", "oil_price_index", "fuel_pressure",
    "hour", "day_of_week", "month",
    "is_weekend", "is_public_holiday", "peak_period",
    "hour_sin", "hour_cos", "dow_sin", "dow_cos", "mon_sin", "mon_cos",
    "temp_x_demand", "gas_x_demand_gap",
    "demand_mw", "available_capacity_mw",
    "temperature_proxy", "rainfall_proxy",
    "coal_generation_mw", "gas_generation_mw",
    "hydro_generation_mw", "solar_generation_mw",
    "reserve_margin_pct",
]

TRAIN_FRAC     = 0.70
VAL_FRAC       = 0.15
CI_LOWER       = 10    # 10th percentile → 80 % prediction interval
CI_UPPER       = 90    # 90th percentile
N_SAMPLE_ROWS  = 96    # rows in sample_forecast.json (2 days at 30-min)
TOP_FEATURES_N = 30


# ─── Backend detection ────────────────────────────────────────────────────────

def detect_backend() -> str:
    for name, pkg in [("lightgbm", "lightgbm"), ("xgboost", "xgboost")]:
        try:
            __import__(pkg)
            log.info("Backend: %s", name)
            return name
        except ImportError:
            pass
    log.info("Backend: randomforest  "
             "(install lightgbm for better performance: pip install lightgbm)")
    return "randomforest"


# ─── Model hyperparameter dicts ───────────────────────────────────────────────

def _lgb_base() -> Dict:
    return dict(learning_rate=0.05, n_estimators=800, max_depth=7, num_leaves=63,
                min_child_samples=20, subsample=0.8, colsample_bytree=0.8,
                reg_alpha=0.1, reg_lambda=0.1, random_state=42, n_jobs=-1, verbose=-1)

def _xgb_base() -> Dict:
    return dict(n_estimators=800, learning_rate=0.05, max_depth=7,
                subsample=0.8, colsample_bytree=0.8, random_state=42,
                n_jobs=-1, verbosity=0)

def _rf_base() -> Dict:
    return dict(n_estimators=300, max_depth=15, min_samples_leaf=20,
                max_features=0.6, random_state=42, n_jobs=-1)


# ─── Model factories ─────────────────────────────────────────────────────────

def make_point_model(backend: str) -> Any:
    if backend == "lightgbm":
        import lightgbm as lgb
        p = _lgb_base()
        p.update(objective="regression_l1", metric=["mae", "rmse"])
        return lgb.LGBMRegressor(**p)
    if backend == "xgboost":
        import xgboost as xgb
        p = _xgb_base()
        p.update(objective="reg:absoluteerror", eval_metric="mae",
                 early_stopping_rounds=50)
        return xgb.XGBRegressor(**p)
    from sklearn.ensemble import RandomForestRegressor
    return RandomForestRegressor(**_rf_base())


def make_quantile_model(backend: str, alpha: float) -> Optional[Any]:
    """Return a quantile estimator, or None (RF uses tree-distribution CI)."""
    if backend == "lightgbm":
        import lightgbm as lgb
        p = _lgb_base()
        p.update(objective="quantile", alpha=alpha, metric="quantile", n_estimators=600)
        return lgb.LGBMRegressor(**p)
    if backend == "xgboost":
        import xgboost as xgb
        p = _xgb_base()
        try:
            p.update(objective="reg:quantileerror", quantile_alpha=alpha, n_estimators=600)
            return xgb.XGBRegressor(**p)
        except TypeError:
            log.warning("XGBoost quantile_alpha unsupported; using residual CI")
            return None
    return None   # RF: post-hoc from tree distribution


# ─── Fitting helpers ──────────────────────────────────────────────────────────

def _fit_model(backend: str, model: Any,
               X_tr: np.ndarray, y_tr: np.ndarray,
               X_val: np.ndarray, y_val: np.ndarray,
               label: str) -> Any:
    if backend == "lightgbm":
        import lightgbm as lgb
        model.fit(X_tr, y_tr, eval_set=[(X_val, y_val)],
                  callbacks=[lgb.early_stopping(50, verbose=False),
                              lgb.log_evaluation(200)])
    elif backend == "xgboost":
        model.fit(X_tr, y_tr, eval_set=[(X_val, y_val)], verbose=False)
    else:
        model.fit(X_tr, y_tr)
    return model


# ─── Data loading & chronological split ──────────────────────────────────────

def load_dataset(path: Path) -> pd.DataFrame:
    df = pd.read_parquet(path) if path.suffix.lower() == ".parquet" else pd.read_csv(path)
    df["timestamp"] = pd.to_datetime(df["timestamp"], errors="coerce")
    df = df.sort_values("timestamp").reset_index(drop=True)
    log.info("Dataset loaded: %s rows × %d cols", f"{len(df):,}", len(df.columns))
    return df


def time_split(
    df: pd.DataFrame,
    target_col: str,
    feature_cols: List[str],
    train_frac: float,
    val_frac: float,
) -> Tuple[
    np.ndarray, np.ndarray,
    np.ndarray, np.ndarray,
    np.ndarray, np.ndarray,
    pd.DataFrame,
    Dict,
]:
    """
    Drop NaN target rows, then strict chronological 70/15/15 split.
    Returns X_tr, y_tr, X_val, y_val, X_te, y_te, valid_df, split_info.
    valid_df retains TARGET column for directional accuracy computation.
    """
    feat_present = [c for c in feature_cols if c in df.columns]
    valid_df = df.dropna(subset=[target_col]).reset_index(drop=True)
    n = len(valid_df)
    i_train = int(n * train_frac)
    i_val   = int(n * (train_frac + val_frac))

    X = valid_df[feat_present].values.astype(np.float32)
    y = valid_df[target_col].values.astype(np.float32)

    split_info = {
        "total_rows":   n,
        "train_rows":   i_train,
        "val_rows":     i_val - i_train,
        "test_rows":    n - i_val,
        "train_end":    str(valid_df["timestamp"].iloc[i_train - 1].date()),
        "val_end":      str(valid_df["timestamp"].iloc[i_val   - 1].date()),
        "test_start":   str(valid_df["timestamp"].iloc[i_val].date()),
        "test_end":     str(valid_df["timestamp"].iloc[-1].date()),
        "feature_count": len(feat_present),
    }
    return (
        X[:i_train],      y[:i_train],
        X[i_train:i_val], y[i_train:i_val],
        X[i_val:],        y[i_val:],
        valid_df,
        split_info,
    )


# ─── Metrics ──────────────────────────────────────────────────────────────────

def compute_metrics(
    y_true: np.ndarray,
    y_pred: np.ndarray,
    y_current: Optional[np.ndarray] = None,
) -> Dict:
    """
    MAE, RMSE, MAPE, R², and directional accuracy.
    Directional accuracy: fraction of rows where sign(horizon_target - current_smp)
    is correctly predicted (only counted where |movement| > 1 RM/MWh).
    """
    y_true = np.asarray(y_true, np.float64)
    y_pred = np.asarray(y_pred, np.float64)

    mae  = float(mean_absolute_error(y_true, y_pred))
    rmse = float(np.sqrt(mean_squared_error(y_true, y_pred)))
    mape = float(np.mean(np.abs((y_true - y_pred) / np.maximum(np.abs(y_true), 1.0))) * 100)
    r2   = float(r2_score(y_true, y_pred))

    dir_acc: Optional[float] = None
    if y_current is not None and len(y_current) == len(y_true):
        y_curr = np.asarray(y_current, np.float64)
        mask = np.abs(y_true - y_curr) > 1.0
        if mask.sum() > 10:
            dir_acc = float(
                (np.sign(y_true[mask] - y_curr[mask]) ==
                 np.sign(y_pred[mask] - y_curr[mask])).mean()
            )

    return {
        "mae":                  round(mae,  3),
        "rmse":                 round(rmse, 3),
        "mape":                 round(mape, 3),
        "r2":                   round(r2,   4),
        "directional_accuracy": round(dir_acc, 4) if dir_acc is not None else None,
    }


# ─── Feature importance ───────────────────────────────────────────────────────

def extract_feature_importance(
    model: Any, feature_cols: List[str], top_n: int = TOP_FEATURES_N
) -> List[Dict]:
    if not hasattr(model, "feature_importances_"):
        return []
    imps = np.asarray(model.feature_importances_)
    n    = min(len(imps), len(feature_cols))
    pairs = sorted(zip(feature_cols[:n], imps[:n].tolist()),
                   key=lambda x: x[1], reverse=True)
    return [{"feature": k, "importance": round(float(v), 6)} for k, v in pairs[:top_n]]


# ─── Confidence interval prediction ──────────────────────────────────────────

def predict_with_ci(
    backend: str,
    point_model: Any,
    lower_model: Optional[Any],
    upper_model: Optional[Any],
    X: np.ndarray,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Return (y_point, y_lower, y_upper)."""
    y_pred = point_model.predict(X).astype(np.float64)

    if backend in ("lightgbm", "xgboost") and lower_model and upper_model:
        y_lo = lower_model.predict(X).astype(np.float64)
        y_hi = upper_model.predict(X).astype(np.float64)
        y_lo = np.minimum(y_lo, y_pred)   # enforce monotonicity
        y_hi = np.maximum(y_hi, y_pred)
    else:
        # RandomForest: percentile of per-tree predictions
        tree_preds = np.column_stack(
            [tree.predict(X) for tree in point_model.estimators_]
        )  # (n_samples, n_estimators)
        y_lo = np.percentile(tree_preds, CI_LOWER, axis=1).astype(np.float64)
        y_hi = np.percentile(tree_preds, CI_UPPER, axis=1).astype(np.float64)

    return y_pred, y_lo, y_hi


# ─── Per-horizon training ─────────────────────────────────────────────────────

def train_horizon(
    horizon_key: str,
    df: pd.DataFrame,
    feature_cols: List[str],
    backend: str,
    train_frac: float,
) -> Tuple[Dict, Dict]:
    """
    Train point + CI models for one forecast horizon.
    Returns (bundle_dict, metrics_dict).
    """
    horizon_col = HORIZON_MAP[horizon_key]
    log.info("─── Horizon: %s  target: %-12s  backend: %s ─────────────",
             horizon_key, horizon_col, backend)

    X_tr, y_tr, X_val, y_val, X_te, y_te, valid_df, split_info = time_split(
        df, horizon_col, feature_cols, train_frac, VAL_FRAC
    )
    log.info("  Split  train=%s  val=%s  test=%s  [%s → %s]",
             f"{split_info['train_rows']:,}", f"{split_info['val_rows']:,}",
             f"{split_info['test_rows']:,}",
             split_info["test_start"], split_info["test_end"])

    n = len(valid_df)
    i_train = int(n * train_frac)
    i_val   = int(n * (train_frac + VAL_FRAC))

    def _ycur(a: int, b: int) -> Optional[np.ndarray]:
        return (valid_df[TARGET].iloc[a:b].values.astype(np.float64)
                if TARGET in valid_df.columns else None)

    # Point model
    log.info("  Training point model...")
    point = _fit_model(backend, make_point_model(backend),
                       X_tr, y_tr, X_val, y_val, "point")

    # Quantile models (LGB / XGB only; RF uses tree distribution)
    lower_m = upper_m = None
    if backend in ("lightgbm", "xgboost"):
        log.info("  Training quantile models q%d / q%d...", CI_LOWER, CI_UPPER)
        q_lo = make_quantile_model(backend, CI_LOWER / 100)
        q_hi = make_quantile_model(backend, CI_UPPER / 100)
        if q_lo:
            lower_m = q_lo.fit(X_tr, y_tr)
        if q_hi:
            upper_m = q_hi.fit(X_tr, y_tr)
    else:
        log.info("  CI: RandomForest tree-distribution percentiles")

    # Evaluate
    tr_pred  = point.predict(X_tr).astype(np.float64)
    val_pred = point.predict(X_val).astype(np.float64)
    te_pred  = point.predict(X_te).astype(np.float64)

    train_m = compute_metrics(y_tr,  tr_pred,  _ycur(0,       i_train))
    val_m   = compute_metrics(y_val, val_pred, _ycur(i_train, i_val))
    test_m  = compute_metrics(y_te,  te_pred,  _ycur(i_val,   n))

    _da = lambda m: f"{m['directional_accuracy']:.3f}" if m.get("directional_accuracy") else "—"
    log.info("  Train  MAE=%.1f  RMSE=%.1f  R²=%.3f  DirAcc=%s",
             train_m["mae"], train_m["rmse"], train_m["r2"], _da(train_m))
    log.info("  Val    MAE=%.1f  RMSE=%.1f  R²=%.3f",
             val_m["mae"], val_m["rmse"], val_m["r2"])
    log.info("  Test   MAE=%.1f  RMSE=%.1f  R²=%.3f  DirAcc=%s",
             test_m["mae"], test_m["rmse"], test_m["r2"], _da(test_m))

    metrics = {
        "horizon": horizon_key, "target_column": horizon_col,
        "backend": backend, "ci_lower_pct": CI_LOWER, "ci_upper_pct": CI_UPPER,
        "split": split_info,
        "train": train_m, "val": val_m, "test": test_m,
    }
    bundle = {
        "horizon": horizon_key, "backend": backend,
        "feature_cols": [c for c in feature_cols if c in df.columns],
        "split_info": split_info,
        "point_model": point, "lower_model": lower_m, "upper_model": upper_m,
    }
    return bundle, metrics


# ─── Artifact helpers ─────────────────────────────────────────────────────────

def save_model_bundle(bundle: Dict, horizon_key: str) -> Path:
    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    path = ARTIFACTS_DIR / f"model_{horizon_key}.joblib"
    joblib.dump(bundle, path, compress=3)
    log.info("  Saved: %s  (%.1f MB)", path.name, path.stat().st_size / 1e6)
    return path


def build_feature_importance(bundles: Dict[str, Dict],
                              feature_cols: List[str]) -> Dict[str, List[Dict]]:
    out: Dict[str, List[Dict]] = {}
    for key, bundle in bundles.items():
        fi = extract_feature_importance(bundle["point_model"], feature_cols)
        out[key] = fi
        if fi:
            top5 = ", ".join(f"{e['feature']}={e['importance']:.4f}" for e in fi[:5])
            log.info("  [%s] top-5: %s", key, top5)
    return out


def build_sample_forecast(
    df: pd.DataFrame,
    bundles: Dict[str, Dict],
    feature_cols: List[str],
    n_rows: int = N_SAMPLE_ROWS,
) -> List[Dict]:
    """
    Return n_rows prediction records from the test-set window where all four
    horizon targets are non-null.  Each record contains per-horizon
    {actual, predicted, ci_lower, ci_upper}.
    """
    hcols = list(HORIZON_MAP.values())
    all_valid = df.dropna(subset=hcols).reset_index(drop=True)
    if len(all_valid) == 0:
        log.warning("No fully-valid rows; sample forecast uses horizon_1d only")
        all_valid = df.dropna(subset=["horizon_1d"]).reset_index(drop=True)

    n        = len(all_valid)
    te_start = int(n * (TRAIN_FRAC + VAL_FRAC))
    test_df  = all_valid.iloc[te_start:].reset_index(drop=True)
    if len(test_df) == 0:
        log.warning("Empty test window for sample forecast")
        return []

    sample_df    = test_df.tail(n_rows).reset_index(drop=True)
    feat_present = [c for c in feature_cols if c in sample_df.columns]
    X_sample     = sample_df[feat_present].values.astype(np.float32)

    # Batch predictions (avoids repeated per-row RF tree traversal)
    h_preds: Dict[str, Tuple[np.ndarray, np.ndarray, np.ndarray]] = {}
    for key, bundle in bundles.items():
        try:
            h_preds[key] = predict_with_ci(
                bundle["backend"], bundle["point_model"],
                bundle["lower_model"], bundle["upper_model"],
                X_sample,
            )
        except Exception as exc:
            log.warning("  sample_forecast horizon %s failed: %s", key, exc)

    records: List[Dict] = []
    for i in range(len(sample_df)):
        row = sample_df.iloc[i]
        rec: Dict[str, Any] = {
            "timestamp": str(row["timestamp"]),
            "smp_current_rm_mwh": (
                round(float(row[TARGET]), 2) if TARGET in row.index else None
            ),
        }
        for key, col in HORIZON_MAP.items():
            if key not in h_preds:
                continue
            actual = (round(float(row[col]), 2)
                      if col in row.index and not pd.isna(row[col]) else None)
            y_pt, y_lo, y_hi = h_preds[key]
            rec[f"horizon_{key}"] = {
                "actual_rm_mwh":    actual,
                "predicted_rm_mwh": round(float(y_pt[i]), 2),
                "ci_lower_rm_mwh":  round(float(y_lo[i]), 2),
                "ci_upper_rm_mwh":  round(float(y_hi[i]), 2),
                "ci_pct":           f"{CI_LOWER}-{CI_UPPER}",
            }
        records.append(rec)
    return records


# ─── CLI ──────────────────────────────────────────────────────────────────────

def main() -> int:
    global ARTIFACTS_DIR   # declared first so assignment is unambiguous
    ap = argparse.ArgumentParser(
        description="Train multi-horizon SMP baseline models",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    ap.add_argument("--horizons", nargs="+", choices=list(HORIZON_MAP.keys()),
                    default=list(HORIZON_MAP.keys()),
                    help="Horizon(s) to train (default: all four)")
    ap.add_argument("--train-frac", type=float, default=TRAIN_FRAC)
    ap.add_argument("--sample-rows", type=int, default=N_SAMPLE_ROWS)
    ap.add_argument("--artifacts-dir", type=Path, default=None,
                    help=f"Output directory for artifacts (default: ml/artifacts/)")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()

    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)

    if args.artifacts_dir is not None:
        ARTIFACTS_DIR = args.artifacts_dir

    if not args.input.exists():
        log.error("Input not found: %s — run ml/feature_engineering.py first.", args.input)
        return 1

    df = load_dataset(args.input)

    feature_cols  = [c for c in FEATURE_COLUMNS if c in df.columns]
    missing_feats = [c for c in FEATURE_COLUMNS if c not in df.columns]
    if missing_feats:
        log.warning("Skipping %d missing feature cols: %s", len(missing_feats), missing_feats)
    log.info("Using %d / %d feature columns", len(feature_cols), len(FEATURE_COLUMNS))

    for key in args.horizons:
        if HORIZON_MAP[key] not in df.columns:
            log.error("Horizon column '%s' missing — re-run ml/feature_engineering.py.",
                      HORIZON_MAP[key])
            return 1

    backend = detect_backend()

    all_bundles: Dict[str, Dict] = {}
    all_metrics: Dict[str, Dict] = {}

    for key in args.horizons:
        bundle, metrics = train_horizon(key, df, feature_cols, backend, args.train_frac)
        all_bundles[key] = bundle
        all_metrics[key] = metrics
        save_model_bundle(bundle, key)

    log.info("Extracting feature importances...")
    feat_importance = build_feature_importance(all_bundles, feature_cols)

    log.info("Building sample forecast (%d rows)...", args.sample_rows)
    sample_forecast = build_sample_forecast(df, all_bundles, feature_cols, args.sample_rows)

    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    run_meta = {
        "trained_at":    datetime.now(tz=timezone.utc).isoformat(),
        "backend":       backend,
        "horizons":      args.horizons,
        "input_path":    str(args.input),
        "feature_count": len(feature_cols),
        "ci_lower_pct":  CI_LOWER,
        "ci_upper_pct":  CI_UPPER,
    }
    (ARTIFACTS_DIR / "metrics.json").write_text(
        json.dumps({"run": run_meta, "horizons": all_metrics}, indent=2, default=str),
        encoding="utf-8",
    )
    (ARTIFACTS_DIR / "feature_importance.json").write_text(
        json.dumps(feat_importance, indent=2, default=str), encoding="utf-8"
    )
    (ARTIFACTS_DIR / "sample_forecast.json").write_text(
        json.dumps(sample_forecast, indent=2, default=str), encoding="utf-8"
    )
    log.info("Artifacts: %s", ARTIFACTS_DIR.relative_to(PROJECT_ROOT))

    log.info("════ Test-set Results ════════════════════════════════════════")
    log.info("  %-8s  %-7s  %-7s  %-7s  %-6s  %s",
             "horizon", "MAE", "RMSE", "MAPE%", "R²", "DirAcc")
    log.info("  %s", "─" * 56)
    for key in args.horizons:
        m  = all_metrics[key]["test"]
        da = f"{m['directional_accuracy']:.3f}" if m.get("directional_accuracy") else "  —  "
        log.info("  %-8s  %-7.1f  %-7.1f  %-7.1f  %-6.3f  %s",
                 key, m["mae"], m["rmse"], m["mape"], m["r2"], da)

    return 0


if __name__ == "__main__":
    sys.exit(main())
