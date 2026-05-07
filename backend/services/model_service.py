# ─────────────────────────────────────────────────────────────────────────────
# services/model_service.py — ML model bundle loading and series inference
#
# Loads the four joblib bundles produced by ml/train_baseline_model.py and
# exposes batch series prediction for all forecast horizons.
#
# Horizon display resolutions returned by predict_series():
#   1d  →  48 points  × 30 min
#   7d  → 168 points  × 1 hour
#  30d  →  30 points  × 1 day
#  90d  →  90 points  × 1 day
# ─────────────────────────────────────────────────────────────────────────────

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import httpx
import joblib
import numpy as np
import pandas as pd

from config import get_settings

log = logging.getLogger(__name__)

# ─── Horizon display config ───────────────────────────────────────────────────

HORIZON_CONFIG: Dict[str, Dict] = {
    "1d":  {"display_periods": 48,  "freq_min": 30,   "resolution": "30-min"},
    "7d":  {"display_periods": 168, "freq_min": 60,   "resolution": "1-hour"},
    "30d": {"display_periods": 30,  "freq_min": 1440, "resolution": "1-day"},
    "90d": {"display_periods": 90,  "freq_min": 1440, "resolution": "1-day"},
}

# Malaysia public holidays 2026 (representative set)
_MY_HOLIDAYS_2026 = {
    "2026-01-01", "2026-01-29", "2026-01-30",
    "2026-02-01", "2026-03-31", "2026-04-13",
    "2026-04-14", "2026-05-01", "2026-05-12",
    "2026-06-04", "2026-07-07", "2026-08-31",
    "2026-09-16", "2026-10-20", "2026-10-21",
    "2026-11-05", "2026-12-25",
}

# Canonical feature column order (must match ml/train_baseline_model.py)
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


# ─── Feature matrix construction ─────────────────────────────────────────────

def _build_feature_matrix(timestamps: List[datetime], inputs: Dict) -> pd.DataFrame:
    """
    Build a DataFrame (one row per timestamp) for model inference.
    Time-varying features (hour, day-of-week, etc.) change per row.
    Market inputs (demand, fuel prices) are held constant — nowcast approach.
    """
    demand_mw = float(inputs.get("demand_mw", 16000))
    cap_mw    = float(inputs.get("available_capacity_mw", demand_mw * 1.35))
    gas_gen   = float(inputs.get("gas_generation_mw",   demand_mw * 0.42))
    coal_gen  = float(inputs.get("coal_generation_mw",  demand_mw * 0.38))
    hydro_gen = float(inputs.get("hydro_generation_mw", demand_mw * 0.15))
    solar_gen = float(inputs.get("solar_generation_mw", demand_mw * 0.05))
    gen_mw    = max(gas_gen + coal_gen + hydro_gen + solar_gen, 1.0)

    gas_pi  = float(inputs.get("gas_price_index",  100.0))
    coal_pi = float(inputs.get("coal_price_index", 100.0))
    oil_pi  = float(inputs.get("oil_price_index",  100.0))
    temp    = float(inputs.get("temperature_proxy", 29.0))
    rain    = float(inputs.get("rainfall_proxy", 5.0))
    smp_lag = float(inputs.get("smp_lag_1", 184.0))

    reserve_margin = (cap_mw - demand_mw) / cap_mw * 100 if cap_mw > 0 else 0.0
    gap            = cap_mw - demand_mw
    fuel_pressure  = 0.45 * (gas_pi - 100) + 0.35 * (coal_pi - 100) + 0.20 * (oil_pi - 100)
    smp_std_proxy  = abs(smp_lag * 0.05)

    rows: List[Dict] = []
    for dt in timestamps:
        h      = dt.hour
        dow    = dt.weekday()
        month  = dt.month
        ds     = dt.strftime("%Y-%m-%d")
        holi   = 1 if ds in _MY_HOLIDAYS_2026 else 0
        wknd   = 1 if dow >= 5 else 0
        peak   = 1 if (8 <= h < 22 and not wknd and not holi) else 0

        rows.append({
            "smp_lag_1": smp_lag, "smp_lag_24": smp_lag,
            "smp_lag_48": smp_lag, "smp_lag_168": smp_lag,
            "demand_lag_1": demand_mw, "demand_lag_24": demand_mw,
            "smp_roll_avg_24p": smp_lag, "smp_roll_avg_7d": smp_lag,
            "smp_roll_std_24p": smp_std_proxy, "smp_roll_std_7d": smp_std_proxy,
            "demand_roll_avg_24p": demand_mw, "demand_roll_avg_7d": demand_mw,
            "demand_supply_gap": gap,
            "reserve_margin": reserve_margin,
            "gas_mix_pct":       gas_gen  / gen_mw * 100,
            "coal_mix_pct":      coal_gen / gen_mw * 100,
            "renewable_mix_pct": (hydro_gen + solar_gen) / gen_mw * 100,
            "coal_price_index": coal_pi, "gas_price_index": gas_pi,
            "oil_price_index":  oil_pi,  "fuel_pressure":   fuel_pressure,
            "hour": h, "day_of_week": dow, "month": month,
            "is_weekend": wknd, "is_public_holiday": holi, "peak_period": peak,
            "hour_sin": np.sin(2 * np.pi * h / 48),
            "hour_cos": np.cos(2 * np.pi * h / 48),
            "dow_sin":  np.sin(2 * np.pi * dow / 7),
            "dow_cos":  np.cos(2 * np.pi * dow / 7),
            "mon_sin":  np.sin(2 * np.pi * (month - 1) / 12),
            "mon_cos":  np.cos(2 * np.pi * (month - 1) / 12),
            "temp_x_demand":    temp * demand_mw / 1e4,
            "gas_x_demand_gap": gas_pi * max(gap, 0) / 1e4,
            "demand_mw": demand_mw, "available_capacity_mw": cap_mw,
            "temperature_proxy": temp, "rainfall_proxy": rain,
            "coal_generation_mw": coal_gen, "gas_generation_mw": gas_gen,
            "hydro_generation_mw": hydro_gen, "solar_generation_mw": solar_gen,
            "reserve_margin_pct": reserve_margin,
        })

    return pd.DataFrame(rows)


# ─── Model service ────────────────────────────────────────────────────────────

class ModelService:
    """
    Loads all four horizon joblib bundles and exposes:
      - predict_series()   — full time-series forecast with CI
      - get_metrics()      — from ml/artifacts/metrics.json
      - get_feature_importance() — from ml/artifacts/feature_importance.json
      - call_azureml_endpoint()  — HTTP call to deployed AML endpoint
    """

    def __init__(self, artifacts_dir: Path) -> None:
        self._artifacts_dir = artifacts_dir
        self._bundles: Dict[str, Dict] = {}
        self._metrics: Dict[str, Any] = {}
        self._feature_importance: Dict[str, List] = {}

    # ─── Loading ──────────────────────────────────────────────────────────────

    def load_all(self) -> None:
        """Load all four model bundles plus metric JSON artifacts."""
        log.info("Loading model bundles from: %s", self._artifacts_dir)
        for horizon in ("1d", "7d", "30d", "90d"):
            path = self._artifacts_dir / f"model_{horizon}.joblib"
            if path.exists():
                try:
                    self._bundles[horizon] = joblib.load(path)
                    log.info(
                        "  Loaded model_%s.joblib  backend=%s",
                        horizon, self._bundles[horizon].get("backend"),
                    )
                except Exception as exc:
                    log.warning("  Could not load model_%s.joblib: %s", horizon, exc)
            else:
                log.warning("  model_%s.joblib not found at %s", horizon, path)

        for fname, attr in (
            ("metrics.json", "_metrics"),
            ("feature_importance.json", "_feature_importance"),
        ):
            fpath = self._artifacts_dir / fname
            if fpath.exists():
                try:
                    setattr(self, attr, json.loads(fpath.read_text(encoding="utf-8")))
                except Exception as exc:
                    log.warning("  Could not load %s: %s", fname, exc)

        log.info("Models loaded: %s", list(self._bundles.keys()))

    def available_horizons(self) -> List[str]:
        return list(self._bundles.keys())

    def get_metrics(self) -> Dict[str, Any]:
        return self._metrics

    def get_feature_importance(self) -> Dict[str, List]:
        return self._feature_importance

    def get_top_drivers(self, horizon: str, n: int = 5) -> List[Dict]:
        return self._feature_importance.get(horizon, [])[:n]

    def get_backend(self, horizon: str) -> str:
        return self._bundles.get(horizon, {}).get("backend", "unknown")

    # ─── Series prediction ─────────────────────────────────────────────────────

    def predict_series(
        self,
        horizon: str,
        start_ts: datetime,
        inputs: Dict,
    ) -> Tuple[List[datetime], np.ndarray, np.ndarray, np.ndarray, str]:
        """
        Generate a forecast series for the given horizon.

        Returns: (timestamps, y_point, y_lower, y_upper, backend_name)
        """
        if horizon not in self._bundles:
            raise ValueError(
                f"Model bundle for horizon '{horizon}' not loaded. "
                "Run ml/train_baseline_model.py first."
            )

        cfg      = HORIZON_CONFIG[horizon]
        n        = cfg["display_periods"]
        freq_min = cfg["freq_min"]
        bundle   = self._bundles[horizon]
        feat_cols = bundle.get("feature_cols", FEATURE_COLUMNS)
        backend  = bundle.get("backend", "randomforest")

        # Future timestamps at display resolution
        timestamps = [
            start_ts + timedelta(minutes=freq_min * (i + 1))
            for i in range(n)
        ]

        # Build feature matrix
        df = _build_feature_matrix(timestamps, inputs)
        for col in feat_cols:
            if col not in df.columns:
                df[col] = 0.0
        X = df[feat_cols].values.astype(np.float32)

        # Point predictions (vectorized)
        point_model = bundle["point_model"]
        y_pt = point_model.predict(X)

        # CI predictions
        lower_model = bundle.get("lower_model")
        upper_model = bundle.get("upper_model")

        if backend in ("lightgbm", "xgboost") and lower_model and upper_model:
            y_lo = lower_model.predict(X)
            y_hi = upper_model.predict(X)
            y_lo = np.minimum(y_lo, y_pt)
            y_hi = np.maximum(y_hi, y_pt)
        else:
            # RandomForest — tree-distribution percentiles (vectorized across all points)
            trees = point_model.estimators_
            tree_matrix = np.array([t.predict(X) for t in trees])  # (n_est, n_pts)
            y_lo = np.percentile(tree_matrix, 10, axis=0)
            y_hi = np.percentile(tree_matrix, 90, axis=0)

        # Physical plausibility clamp (Malaysian NEM: 0–1800 RM/MWh)
        y_pt = np.clip(y_pt, 0, 1800).astype(float)
        y_lo = np.clip(y_lo, 0, y_pt).astype(float)
        y_hi = np.clip(y_hi, y_pt, 1800).astype(float)

        return timestamps, y_pt, y_lo, y_hi, backend

    # ─── AML endpoint ─────────────────────────────────────────────────────────

    def call_azureml_endpoint(
        self,
        endpoint_url: str,
        api_key: str,
        payload: Dict,
    ) -> Dict:
        """
        POST to the Azure ML managed online endpoint and return the response dict.
        Uses the same JSON contract as ml/score.py POST /score.
        """
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        resp = httpx.post(endpoint_url, json=payload, headers=headers, timeout=30.0)
        resp.raise_for_status()
        return resp.json()


# ─── Dependency injection ──────────────────────────────────────────────────────

@lru_cache
def get_model_service() -> ModelService:
    """Return a singleton ModelService with all bundles loaded."""
    settings = get_settings()
    service  = ModelService(settings.get_artifacts_dir())
    service.load_all()
    return service
