"""
feature_engineering.py — Feature engineering pipeline for Malaysia NEM SMP forecasting

Reads from:
  data/curated/energy_market_features.parquet   (primary — from generate_synthetic_energy_data.py)
  data/raw/synthetic_energy_market_data.csv      (fallback)
  data/curated/<other curated files>             (demand, fuel, GSO — merged if present)

Writes to:
  data/curated/smp_training_dataset.parquet

Features produced:
  Lag features        — smp_lag_1, _24, _48, _168  |  demand_lag_1, _24
  Rolling averages    — SMP 24-period, 7-day  |  demand 24-period, 7-day
  Supply/mix ratios   — demand_supply_gap, reserve_margin, gas_mix_pct,
                         coal_mix_pct, renewable_mix_pct
  Fuel indices        — coal_price_index, gas_price_index, oil_price_index
  Calendar            — hour, day_of_week, month, is_weekend, is_public_holiday,
                         peak_period
  Cyclical encodings  — sin/cos for hour, day-of-week, month
  Interactions        — temp_x_demand, fuel_pressure, gas_x_demand_gap

Horizon labels (future SMP targets for multi-step forecasting):
  horizon_1d, horizon_7d, horizon_30d, horizon_90d

Data-validation report written to:
  data/curated/feature_validation_report.json

Usage:
  python ml/feature_engineering.py
  python ml/feature_engineering.py --input data/curated/energy_market_features.parquet
  python ml/feature_engineering.py --no-drop-na   # keep rows with NaN (for inspection)
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
import pandas as pd

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).parent.parent
CURATED_DIR  = PROJECT_ROOT / "data" / "curated"
RAW_DIR      = PROJECT_ROOT / "data" / "raw"

PRIMARY_INPUT   = CURATED_DIR / "energy_market_features.parquet"
FALLBACK_CSV    = RAW_DIR     / "synthetic_energy_market_data.csv"
OUTPUT_PARQUET  = CURATED_DIR / "smp_training_dataset.parquet"
VALIDATION_JSON = CURATED_DIR / "feature_validation_report.json"

TARGET = "smp_rm_per_mwh"

# Lag sizes in number of half-hour periods (dataset is 30-min by default).
# If the dataset turns out to be hourly the same variable names still work —
# the caller passes periods_per_day to the lag builders.
_LAGS_SMP    = [1, 24, 48, 168]   # 30-min: 1=30min, 24=12h, 48=24h, 168=84h
_LAGS_DEMAND = [1, 24]

# Rolling window sizes (in periods — resolved at runtime based on freq).
# Keys are human-readable labels; values are computed below once freq is known.
_ROLL_LABELS = {
    "24p": None,    # 24 periods  (12h at 30-min, 24h at hourly)
    "7d":  None,    # 7 days
}

# IQR multiplier for outlier detection
_IQR_OUTLIER_K = 5.0

# Maximum fraction of missing values allowed before raising a warning
_MISSING_WARN_PCT = 0.05

# Maximum age of the most-recent timestamp before flagging as stale (days)
_FRESHNESS_WARN_DAYS = 2


# ─── Data loading ────────────────────────────────────────────────────────────

def _load_primary(path: Path) -> pd.DataFrame:
    suffix = path.suffix.lower()
    if suffix == ".parquet":
        return pd.read_parquet(path)
    return pd.read_csv(path, encoding="utf-8-sig")


def load_input(explicit_path: Path | None) -> Tuple[pd.DataFrame, Path]:
    """
    Load the main dataset.  Priority:
      1. Explicit --input argument
      2. data/curated/energy_market_features.parquet
      3. data/raw/synthetic_energy_market_data.csv
    """
    for candidate in filter(None, [explicit_path, PRIMARY_INPUT, FALLBACK_CSV]):
        if candidate.exists():
            log.info("Loading input: %s", candidate.relative_to(PROJECT_ROOT))
            df = _load_primary(candidate)
            return df, candidate
    raise FileNotFoundError(
        "No input dataset found. Run ml/generate_synthetic_energy_data.py first."
    )


def _detect_freq(df: pd.DataFrame) -> Tuple[int, str]:
    """
    Infer dataset time resolution from the first non-null timestamp differences.
    Returns (periods_per_day, label).
    """
    ts = pd.to_datetime(df["timestamp"], utc=False).sort_values().dropna()
    diffs = ts.diff().dropna().dt.total_seconds()
    median_sec = diffs.median()
    if median_sec <= 1_801:   # ≈30 min
        return 48, "30min"
    return 24, "1h"


# ─── Validation ──────────────────────────────────────────────────────────────

def validate_input(df: pd.DataFrame, freq_label: str) -> Dict:
    """
    Run data-quality checks and return a structured report dict.
    Issues are classified as 'error' (pipeline should stop) or 'warning'.
    """
    issues: List[Dict] = []
    n = len(df)

    def _issue(level: str, check: str, detail: str) -> None:
        issues.append({"level": level, "check": check, "detail": detail})
        fn = log.error if level == "error" else log.warning
        fn("[Validation] %s: %s", check, detail)

    # ── 1. Target column present ──────────────────────────────────────────────
    if TARGET not in df.columns:
        _issue("error", "missing_target",
               f"Required target column '{TARGET}' not found. "
               f"Available: {list(df.columns)}")
        return {"passed": False, "issues": issues, "row_count": n,
                "timestamp": datetime.now(tz=timezone.utc).isoformat()}

    # ── 2. Timestamp column ───────────────────────────────────────────────────
    if "timestamp" not in df.columns:
        _issue("error", "missing_timestamp", "No 'timestamp' column found.")

    # ── 3. Missing values ─────────────────────────────────────────────────────
    for col in df.columns:
        null_pct = df[col].isnull().mean()
        if null_pct > _MISSING_WARN_PCT:
            _issue("warning", "missing_values",
                   f"{col}: {null_pct:.1%} missing")

    # ── 4. Duplicate timestamps ───────────────────────────────────────────────
    if "timestamp" in df.columns:
        n_dups = df["timestamp"].duplicated().sum()
        if n_dups > 0:
            _issue("warning", "duplicate_timestamps",
                   f"{n_dups} duplicate timestamp values ({n_dups/n:.2%})")

    # ── 5. Negative values in magnitude columns ───────────────────────────────
    non_neg_cols = [c for c in df.columns
                    if any(kw in c for kw in ("_mw", "_mwh", "price", "index", "pct", "proxy"))]
    for col in non_neg_cols:
        if col in df.columns and pd.api.types.is_numeric_dtype(df[col]):
            n_neg = (df[col] < 0).sum()
            if n_neg > 0:
                _issue("warning", "negative_values",
                       f"{col}: {n_neg} negative values")

    # ── 6. Outliers (IQR method) on target ───────────────────────────────────
    q1 = df[TARGET].quantile(0.25)
    q3 = df[TARGET].quantile(0.75)
    iqr = q3 - q1
    lo  = q1 - _IQR_OUTLIER_K * iqr
    hi  = q3 + _IQR_OUTLIER_K * iqr
    n_outliers = ((df[TARGET] < lo) | (df[TARGET] > hi)).sum()
    if n_outliers > 0:
        _issue("warning", "outliers",
               f"{TARGET}: {n_outliers} values outside [{lo:.1f}, {hi:.1f}] "
               f"(IQR×{_IQR_OUTLIER_K})")

    # ── 7. Data freshness ─────────────────────────────────────────────────────
    if "timestamp" in df.columns:
        try:
            latest = pd.to_datetime(df["timestamp"], utc=False).max()
            latest_naive = latest.replace(tzinfo=None) if hasattr(latest, "tzinfo") else latest
            now_naive = datetime.utcnow()
            age_days = (now_naive - latest_naive).days
            if age_days > _FRESHNESS_WARN_DAYS:
                _issue("warning", "data_freshness",
                       f"Most-recent record is {age_days} days old "
                       f"(threshold: {_FRESHNESS_WARN_DAYS} days)")
        except Exception:
            pass

    # ── 8. Row count ──────────────────────────────────────────────────────────
    periods_per_day = 48 if freq_label == "30min" else 24
    if n < periods_per_day * 7:
        _issue("error", "insufficient_rows",
               f"Only {n} rows — need at least 7 days of data for 168-period lag features.")

    has_errors = any(i["level"] == "error" for i in issues)
    return {
        "passed": not has_errors,
        "row_count": n,
        "freq": freq_label,
        "target": TARGET,
        "issues": issues,
        "timestamp": datetime.now(tz=timezone.utc).isoformat(),
    }


# ─── Feature builders ─────────────────────────────────────────────────────────

def _coerce_timestamp(df: pd.DataFrame) -> pd.DataFrame:
    """Parse timestamp and sort; handle both tz-aware and naive inputs."""
    df = df.copy()
    ts = pd.to_datetime(df["timestamp"], errors="coerce")
    if ts.dt.tz is not None:
        ts = ts.dt.tz_convert("Asia/Kuala_Lumpur")
    df["timestamp"] = ts
    df = df.sort_values("timestamp").drop_duplicates("timestamp").reset_index(drop=True)
    return df


def _lag_features(df: pd.DataFrame, ppd: int) -> pd.DataFrame:
    """
    SMP lags: 1 period, 24 periods, 48 periods, 168 periods (7 days at 30-min = 336).
    Demand lags: 1 period, 24 periods.

    For a 30-min dataset:
      lag 1   = 30 min ago
      lag 24  = 12 hours ago
      lag 48  = 24 hours ago (same period yesterday)
      lag 168 = 84 hours ago   → use ppd*7 for true same-period-last-week
    """
    week_lag = ppd * 7   # same half-hour last week

    for lag in [1, 24, 48]:
        df[f"smp_lag_{lag}"] = df[TARGET].shift(lag)
    df[f"smp_lag_168"] = df[TARGET].shift(week_lag)

    df["demand_lag_1"]  = df["demand_mw"].shift(1)
    df["demand_lag_24"] = df["demand_mw"].shift(24)
    return df


def _rolling_features(df: pd.DataFrame, ppd: int) -> pd.DataFrame:
    """
    Rolling averages over 24-period (half-day) and 7-day windows.
    All rolling calculations are shifted by 1 to avoid target leakage.
    """
    day7 = ppd * 7

    smp_s1    = df[TARGET].shift(1)
    demand_s1 = df["demand_mw"].shift(1)

    df["smp_roll_avg_24p"] = smp_s1.rolling(24,   min_periods=12).mean()
    df["smp_roll_avg_7d"]  = smp_s1.rolling(day7, min_periods=ppd).mean()
    df["smp_roll_std_24p"] = smp_s1.rolling(24,   min_periods=12).std()
    df["smp_roll_std_7d"]  = smp_s1.rolling(day7, min_periods=ppd).std()

    df["demand_roll_avg_24p"] = demand_s1.rolling(24,   min_periods=12).mean()
    df["demand_roll_avg_7d"]  = demand_s1.rolling(day7, min_periods=ppd).mean()
    return df


def _supply_mix_features(df: pd.DataFrame) -> pd.DataFrame:
    """Derive supply/demand gap and generation-mix ratios."""
    gen = df.get("generation_mw", df.get("demand_mw"))   # fallback to demand if gen missing
    cap = df.get("available_capacity_mw", gen * 1.35)    # rough fallback

    df["demand_supply_gap"] = cap - df["demand_mw"]
    # reserve_margin may already exist from the synthetic generator; recompute for consistency
    df["reserve_margin"]    = np.where(
        cap > 0, (cap - df["demand_mw"]) / cap * 100.0, np.nan
    )

    total_gen = gen.replace(0, np.nan)
    df["gas_mix_pct"]       = (df.get("gas_generation_mw",   gen * 0.40) / total_gen * 100).clip(0, 100)
    df["coal_mix_pct"]      = (df.get("coal_generation_mw",  gen * 0.35) / total_gen * 100).clip(0, 100)
    hydro = df.get("hydro_generation_mw", gen * 0.00)
    solar = df.get("solar_generation_mw", gen * 0.00)
    df["renewable_mix_pct"] = ((hydro + solar) / total_gen * 100).clip(0, 100)
    return df


def _fuel_features(df: pd.DataFrame) -> pd.DataFrame:
    """Pass-through fuel price indices; create a composite pressure scalar."""
    for col in ("coal_price_index", "gas_price_index", "oil_price_index"):
        if col not in df.columns:
            df[col] = 100.0   # neutral baseline
    df["fuel_pressure"] = (
        0.45 * (df["gas_price_index"]  - 100.0)
        + 0.35 * (df["coal_price_index"] - 100.0)
        + 0.20 * (df["oil_price_index"]  - 100.0)
    )
    return df


def _calendar_features(df: pd.DataFrame) -> pd.DataFrame:
    """Calendar and cyclical temporal features."""
    ts = df["timestamp"]
    df["hour"]        = ts.dt.hour
    df["day_of_week"] = ts.dt.dayofweek
    df["month"]       = ts.dt.month

    # Pass-through or recompute boolean flags
    df["is_weekend"]        = df.get("is_weekend",        (df["day_of_week"] >= 5).astype(int))
    df["is_public_holiday"] = df.get("is_public_holiday", pd.Series(0, index=df.index))
    if "peak_period" not in df.columns:
        df["peak_period"] = (
            (df["hour"] >= 8) & (df["hour"] < 22)
            & (df["day_of_week"] < 5)
            & (df["is_public_holiday"] == 0)
        ).astype(int)

    # Cyclical encodings
    df["hour_sin"] = np.sin(2 * np.pi * df["hour"]        / 48)   # 48 half-hours in day
    df["hour_cos"] = np.cos(2 * np.pi * df["hour"]        / 48)
    df["dow_sin"]  = np.sin(2 * np.pi * df["day_of_week"] / 7)
    df["dow_cos"]  = np.cos(2 * np.pi * df["day_of_week"] / 7)
    df["mon_sin"]  = np.sin(2 * np.pi * (df["month"] - 1) / 12)
    df["mon_cos"]  = np.cos(2 * np.pi * (df["month"] - 1) / 12)
    return df


def _interaction_features(df: pd.DataFrame) -> pd.DataFrame:
    """Non-linear interaction terms."""
    df["temp_x_demand"] = df.get("temperature_proxy", 29.0) * df["demand_mw"] / 1e4
    df["gas_x_demand_gap"] = df["gas_price_index"] * df["demand_supply_gap"].clip(lower=0) / 1e4
    return df


# ─── Horizon labels ──────────────────────────────────────────────────────────

def _horizon_labels(df: pd.DataFrame, ppd: int) -> pd.DataFrame:
    """
    Create future SMP target columns for multi-horizon forecasting.
      horizon_1d  = mean SMP over next 1 day  (ppd periods)
      horizon_7d  = mean SMP over next 7 days
      horizon_30d = mean SMP over next 30 days
      horizon_90d = mean SMP over next 90 days
    These use rolling forward windows so the last N rows will be NaN.
    """
    smp_rev = df[TARGET][::-1].reset_index(drop=True)
    for label, n_periods in [
        ("horizon_1d",  ppd * 1),
        ("horizon_7d",  ppd * 7),
        ("horizon_30d", ppd * 30),
        ("horizon_90d", ppd * 90),
    ]:
        rolled = (
            smp_rev
            .rolling(window=n_periods, min_periods=int(n_periods * 0.9))
            .mean()[::-1]
            .reset_index(drop=True)
        )
        df[label] = rolled.values
    return df


# ─── Ordered feature column list ─────────────────────────────────────────────

FEATURE_COLUMNS: List[str] = [
    # Lag features
    "smp_lag_1", "smp_lag_24", "smp_lag_48", "smp_lag_168",
    "demand_lag_1", "demand_lag_24",
    # Rolling averages
    "smp_roll_avg_24p", "smp_roll_avg_7d",
    "smp_roll_std_24p", "smp_roll_std_7d",
    "demand_roll_avg_24p", "demand_roll_avg_7d",
    # Supply / mix
    "demand_supply_gap", "reserve_margin",
    "gas_mix_pct", "coal_mix_pct", "renewable_mix_pct",
    # Fuel
    "coal_price_index", "gas_price_index", "oil_price_index", "fuel_pressure",
    # Calendar
    "hour", "day_of_week", "month",
    "is_weekend", "is_public_holiday", "peak_period",
    # Cyclical
    "hour_sin", "hour_cos", "dow_sin", "dow_cos", "mon_sin", "mon_cos",
    # Interactions
    "temp_x_demand", "gas_x_demand_gap",
    # Pass-through raw features (useful for model explainability)
    "demand_mw", "available_capacity_mw",
    "temperature_proxy", "rainfall_proxy",
    "coal_generation_mw", "gas_generation_mw",
    "hydro_generation_mw", "solar_generation_mw",
    "reserve_margin_pct",
]

HORIZON_COLUMNS: List[str] = [
    "horizon_1d", "horizon_7d", "horizon_30d", "horizon_90d",
]


# ─── Pipeline orchestrator ────────────────────────────────────────────────────

def build_features(
    df_raw: pd.DataFrame,
    drop_na: bool = True,
) -> Tuple[pd.DataFrame, Dict]:
    """
    Full feature engineering pipeline.

    Returns
    -------
    features_df : pd.DataFrame
        Rows × (features + target + horizons + timestamp).
    validation_report : dict
    """
    # 0. Normalise timestamp, sort, dedupe
    df = _coerce_timestamp(df_raw)
    ppd, freq_label = _detect_freq(df)
    log.info("Detected freq: %s  (%d periods/day)", freq_label, ppd)

    # 1. Validate raw input before any transformation
    report = validate_input(df, freq_label)
    if not report["passed"]:
        raise ValueError(
            "Input data validation failed. See validation report for details.\n"
            + json.dumps(report["issues"], indent=2)
        )

    n_raw = len(df)
    log.info("Building features on %s rows...", f"{n_raw:,}")

    # 2. Apply feature groups
    df = _supply_mix_features(df)
    df = _fuel_features(df)
    df = _calendar_features(df)
    df = _lag_features(df, ppd)
    df = _rolling_features(df, ppd)
    df = _interaction_features(df)
    df = _horizon_labels(df, ppd)

    # 3. Select output columns (feature + target + horizons + timestamp)
    keep_features  = [c for c in FEATURE_COLUMNS  if c in df.columns]
    keep_horizons  = [c for c in HORIZON_COLUMNS   if c in df.columns]
    out_cols = ["timestamp", TARGET] + keep_features + keep_horizons

    result = df[out_cols].copy()

    # 4. Drop NaN rows (from lag/rolling warm-up)
    n_before = len(result)
    if drop_na:
        # Only require lag/rolling columns to be non-null; horizon NaNs are expected at tail
        lag_roll_cols = [c for c in keep_features if
                         c.startswith(("smp_lag", "demand_lag", "smp_roll", "demand_roll"))]
        result = result.dropna(subset=lag_roll_cols).reset_index(drop=True)
    n_dropped = n_before - len(result)
    log.info("Dropped %d warm-up rows (lag/rolling NaN). Final: %s rows", n_dropped, f"{len(result):,}")

    # 5. Add post-engineering summary to report
    report["features_count"]     = len(keep_features)
    report["horizon_count"]      = len(keep_horizons)
    report["rows_after_dropna"]  = len(result)
    report["rows_dropped_warmup"]= n_dropped
    report["feature_columns"]    = keep_features
    report["horizon_columns"]    = keep_horizons

    # 6. Post-engineering null check
    post_null = result[keep_features + [TARGET]].isnull().sum()
    post_null = post_null[post_null > 0]
    if not post_null.empty:
        report["post_null_counts"] = post_null.to_dict()
        log.warning("Post-engineering nulls remain:\n%s", post_null.to_string())

    return result, report


# ─── CLI ──────────────────────────────────────────────────────────────────────

def main() -> int:
    ap = argparse.ArgumentParser(
        description="Feature engineering pipeline for Malaysia NEM SMP forecasting",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
examples:
  python ml/feature_engineering.py
  python ml/feature_engineering.py --input data/curated/energy_market_features.parquet
  python ml/feature_engineering.py --output data/curated/custom_features.parquet
  python ml/feature_engineering.py --no-drop-na
        """,
    )
    ap.add_argument("--input",      type=Path, default=None,
                    help="Path to input Parquet or CSV (default: auto-detect)")
    ap.add_argument("--output",     type=Path, default=OUTPUT_PARQUET,
                    help=f"Output Parquet path (default: {OUTPUT_PARQUET.name})")
    ap.add_argument("--no-drop-na", action="store_true",
                    help="Keep rows with NaN features (for inspection/debug)")
    ap.add_argument("--verbose",    action="store_true")
    args = ap.parse_args()

    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)

    # Load
    try:
        df_raw, src_path = load_input(args.input)
    except FileNotFoundError as exc:
        log.error("%s", exc)
        return 1

    log.info("Input: %d rows × %d cols", *df_raw.shape)

    # Build
    try:
        features_df, report = build_features(df_raw, drop_na=not args.no_drop_na)
    except ValueError as exc:
        log.error("%s", exc)
        return 1

    # Write output
    out_path = args.output
    out_path.parent.mkdir(parents=True, exist_ok=True)
    features_df.to_parquet(out_path, index=False, engine="pyarrow")
    log.info("Saved: %s  shape=%s", out_path.relative_to(PROJECT_ROOT), features_df.shape)

    # Write validation report
    VALIDATION_JSON.parent.mkdir(parents=True, exist_ok=True)
    with open(VALIDATION_JSON, "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2, default=str)
    log.info("Validation report: %s", VALIDATION_JSON.relative_to(PROJECT_ROOT))

    # Print summary
    log.info("─── Feature engineering summary ────────────────────────")
    log.info("  Input rows            : %s", f"{len(df_raw):,}")
    log.info("  Output rows           : %s", f"{len(features_df):,}")
    log.info("  Feature columns       : %d", report["features_count"])
    log.info("  Horizon labels        : %s", report["horizon_columns"])
    log.info("  Validation issues     : %d", len(report["issues"]))
    log.info("  Target stats (RM/MWh) : mean=%.1f  p50=%.1f  max=%.1f",
             features_df[TARGET].mean(),
             features_df[TARGET].median(),
             features_df[TARGET].max())

    # Print any warnings
    for issue in report["issues"]:
        fn = log.error if issue["level"] == "error" else log.warning
        fn("  [%s] %s: %s", issue["level"].upper(), issue["check"], issue["detail"])

    return 0


if __name__ == "__main__":
    sys.exit(main())


# ─── Public API (importable by train scripts) ─────────────────────────────────

def get_feature_columns() -> List[str]:
    """Return the master list of feature column names."""
    return list(FEATURE_COLUMNS)


def get_horizon_columns() -> List[str]:
    """Return the list of forecast horizon target column names."""
    return list(HORIZON_COLUMNS)
