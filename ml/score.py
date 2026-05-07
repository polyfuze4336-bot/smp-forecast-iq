"""
score.py — Azure ML managed endpoint scoring script + local FastAPI server

This file serves dual roles:

  1. Azure ML scoring script  (AML_MODE = True — default when deployed)
     Called by the AzureML inference server.  `init()` loads the model bundle;
     `run()` receives a JSON string and returns a JSON string.

  2. Local FastAPI server  (python ml/score.py --serve  or  uvicorn ml.score:app)
     Starts a local REST server on port 8000 with the same API contract.
     Used as the fallback when Azure ML deployment is not configured.

─────────────────────────────────────────────────────────────────────────────
Request schema  (POST /score or direct JSON to AML endpoint)
─────────────────────────────────────────────────────────────────────────────
{
  "horizon":           "1d",          // "1d" | "7d" | "30d" | "90d"
  "demand_mw":         18000,
  "available_capacity_mw": 25000,
  "gas_generation_mw": 7000,
  "coal_generation_mw": 6000,
  "hydro_generation_mw": 2500,
  "solar_generation_mw": 800,
  "gas_price_index":   102.5,
  "coal_price_index":  98.0,
  "oil_price_index":   110.0,
  "temperature_proxy": 30.5,
  "rainfall_proxy":    5.2,
  "smp_lag_1":         178.0,         // optional — filled from model bundle if missing
  "scenario_adjustments": {           // optional multipliers
      "demand_scale":  1.05,
      "fuel_scale":    1.10
  }
}

─────────────────────────────────────────────────────────────────────────────
Response schema
─────────────────────────────────────────────────────────────────────────────
{
  "timestamp":        "2026-05-07T16:00:00+08:00",
  "horizon":          "1d",
  "predicted_smp":    184.3,
  "ci_lower":         162.1,
  "ci_upper":         208.7,
  "ci_pct":           "10-90",
  "top_drivers": [
      {"feature": "dow_sin",      "importance": 0.18},
      {"feature": "smp_lag_1",    "importance": 0.14},
      ...
  ],
  "model_name":    "smp-forecast-automl-1d",
  "model_version": "1",
  "backend":       "randomforest",
  "warnings": []
}
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import joblib
import numpy as np
import pandas as pd

log = logging.getLogger(__name__)

PROJECT_ROOT  = Path(__file__).parent.parent
ARTIFACTS_DIR = PROJECT_ROOT / "ml" / "artifacts"

# ─── Constants ───────────────────────────────────────────────────────────────

VALID_HORIZONS = ("1d", "7d", "30d", "90d")
TARGET = "smp_rm_per_mwh"

# Feature columns produced by feature_engineering.py (must match training order)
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

# Malaysia public holidays 2026 (subset — same as generate_synthetic_energy_data.py)
_MY_PUBLIC_HOLIDAYS_2026 = {
    "2026-01-01", "2026-01-29", "2026-01-30",
    "2026-02-01", "2026-03-31", "2026-04-13",
    "2026-04-14", "2026-05-01", "2026-05-12",
    "2026-06-04", "2026-07-07", "2026-08-31",
    "2026-09-16", "2026-10-20", "2026-10-21",
    "2026-11-05", "2026-12-25",
}


# ─── Global model cache (loaded once by init() or _lazy_load()) ───────────────

_models: Dict[str, Dict] = {}          # horizon → bundle
_feature_importance: Dict[str, List]  = {}


# ─── Model loading ────────────────────────────────────────────────────────────

def _model_dir() -> Path:
    """
    Return model directory.
    Azure ML sets AZUREML_MODEL_DIR; local uses ml/artifacts/.
    """
    aml_dir = os.environ.get("AZUREML_MODEL_DIR", "")
    if aml_dir:
        return Path(aml_dir)
    return ARTIFACTS_DIR


def _load_bundle(horizon: str, model_dir: Path) -> Optional[Dict]:
    """Load a joblib model bundle for the given horizon key."""
    path = model_dir / f"model_{horizon}.joblib"
    if not path.exists():
        log.warning("Model bundle not found: %s", path)
        return None
    try:
        bundle = joblib.load(path)
        log.info("  Loaded bundle: model_%s.joblib  backend=%s", horizon, bundle.get("backend"))
        return bundle
    except Exception as exc:
        log.error("  Failed to load %s: %s", path, exc)
        return None


def _load_feature_importance(model_dir: Path) -> Dict[str, List]:
    fi_path = model_dir / "feature_importance.json"
    if fi_path.exists():
        try:
            return json.loads(fi_path.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


def init() -> None:
    """
    Called once by AzureML inference server at pod startup.
    Loads all four horizon model bundles and feature importances.
    """
    global _models, _feature_importance
    model_dir = _model_dir()
    log.info("Loading model bundles from: %s", model_dir)
    for h in VALID_HORIZONS:
        bundle = _load_bundle(h, model_dir)
        if bundle:
            _models[h] = bundle
    _feature_importance = _load_feature_importance(model_dir)
    log.info("Models loaded: %s", list(_models.keys()))


def _lazy_load(horizon: str) -> Optional[Dict]:
    """
    Lazy-load a single bundle on first request (local serving mode).
    Returns None if the bundle is unavailable.
    """
    if horizon not in _models:
        bundle = _load_bundle(horizon, _model_dir())
        if bundle:
            _models[horizon] = bundle
    return _models.get(horizon)


# ─── Feature construction ─────────────────────────────────────────────────────

def _build_feature_row(req: Dict) -> Dict[str, float]:
    """
    Convert a raw scoring request dict into one row of feature values,
    matching the column order expected by the trained model.
    """
    now = datetime.now(tz=timezone.utc).astimezone()
    hour        = now.hour
    dow         = now.weekday()   # 0 = Monday
    month       = now.month
    date_str    = now.strftime("%Y-%m-%d")
    is_holiday  = 1 if date_str in _MY_PUBLIC_HOLIDAYS_2026 else 0
    is_weekend  = 1 if dow >= 5 else 0
    is_peak     = 1 if (8 <= hour < 22 and dow < 5 and not is_holiday) else 0

    demand_mw      = float(req.get("demand_mw", 16000))
    cap_mw         = float(req.get("available_capacity_mw", demand_mw * 1.35))
    gas_gen        = float(req.get("gas_generation_mw",   demand_mw * 0.42))
    coal_gen       = float(req.get("coal_generation_mw",  demand_mw * 0.38))
    hydro_gen      = float(req.get("hydro_generation_mw", demand_mw * 0.15))
    solar_gen      = float(req.get("solar_generation_mw", demand_mw * 0.05))
    generation_mw  = gas_gen + coal_gen + hydro_gen + solar_gen

    gas_pi   = float(req.get("gas_price_index",  100.0))
    coal_pi  = float(req.get("coal_price_index", 100.0))
    oil_pi   = float(req.get("oil_price_index",  100.0))
    temp     = float(req.get("temperature_proxy", 29.0))
    rain     = float(req.get("rainfall_proxy", 5.0))

    # Apply optional scenario adjustments
    adj = req.get("scenario_adjustments") or {}
    if adj.get("demand_scale"):
        demand_mw *= float(adj["demand_scale"])
        cap_mw    *= float(adj["demand_scale"])
    if adj.get("fuel_scale"):
        gas_pi  *= float(adj["fuel_scale"])
        coal_pi *= float(adj["fuel_scale"])
        oil_pi  *= float(adj["fuel_scale"])

    # Derived features
    gen_safe        = max(generation_mw, 1.0)
    reserve_margin  = (cap_mw - demand_mw) / cap_mw * 100 if cap_mw > 0 else 0.0
    fuel_pressure   = 0.45*(gas_pi-100) + 0.35*(coal_pi-100) + 0.20*(oil_pi-100)
    gap             = cap_mw - demand_mw

    # Lag / rolling features — use provided values or fall back to simple estimates
    smp_lag1  = float(req.get("smp_lag_1",  184.0))
    smp_lag24 = float(req.get("smp_lag_24", 184.0))
    smp_lag48 = float(req.get("smp_lag_48", 184.0))
    smp_lag168= float(req.get("smp_lag_168",184.0))
    d_lag1    = float(req.get("demand_lag_1",  demand_mw))
    d_lag24   = float(req.get("demand_lag_24", demand_mw))
    # Rolling averages: if not supplied, use lag-1 as a reasonable proxy
    smp_ra24  = float(req.get("smp_roll_avg_24p", smp_lag1))
    smp_ra7d  = float(req.get("smp_roll_avg_7d",  smp_lag1))
    smp_rs24  = float(req.get("smp_roll_std_24p", abs(smp_lag1 - smp_lag24)))
    smp_rs7d  = float(req.get("smp_roll_std_7d",  smp_rs24))
    d_ra24    = float(req.get("demand_roll_avg_24p", demand_mw))
    d_ra7d    = float(req.get("demand_roll_avg_7d",  demand_mw))

    return {
        "smp_lag_1": smp_lag1,    "smp_lag_24": smp_lag24,
        "smp_lag_48": smp_lag48,  "smp_lag_168": smp_lag168,
        "demand_lag_1": d_lag1,   "demand_lag_24": d_lag24,
        "smp_roll_avg_24p": smp_ra24,  "smp_roll_avg_7d": smp_ra7d,
        "smp_roll_std_24p": smp_rs24,  "smp_roll_std_7d": smp_rs7d,
        "demand_roll_avg_24p": d_ra24, "demand_roll_avg_7d": d_ra7d,
        "demand_supply_gap": gap,
        "reserve_margin": reserve_margin,
        "gas_mix_pct":       gas_gen  / gen_safe * 100,
        "coal_mix_pct":      coal_gen / gen_safe * 100,
        "renewable_mix_pct": (hydro_gen + solar_gen) / gen_safe * 100,
        "coal_price_index": coal_pi,
        "gas_price_index":  gas_pi,
        "oil_price_index":  oil_pi,
        "fuel_pressure":    fuel_pressure,
        "hour": hour,   "day_of_week": dow,   "month": month,
        "is_weekend": is_weekend,   "is_public_holiday": is_holiday,
        "peak_period": is_peak,
        "hour_sin": np.sin(2*np.pi*hour/48),    "hour_cos": np.cos(2*np.pi*hour/48),
        "dow_sin":  np.sin(2*np.pi*dow/7),      "dow_cos":  np.cos(2*np.pi*dow/7),
        "mon_sin":  np.sin(2*np.pi*(month-1)/12),"mon_cos": np.cos(2*np.pi*(month-1)/12),
        "temp_x_demand":    temp * demand_mw / 1e4,
        "gas_x_demand_gap": gas_pi * max(gap, 0) / 1e4,
        "demand_mw":             demand_mw,
        "available_capacity_mw": cap_mw,
        "temperature_proxy":     temp,
        "rainfall_proxy":        rain,
        "coal_generation_mw":    coal_gen,
        "gas_generation_mw":     gas_gen,
        "hydro_generation_mw":   hydro_gen,
        "solar_generation_mw":   solar_gen,
        "reserve_margin_pct":    reserve_margin,
    }


# ─── Prediction helpers ───────────────────────────────────────────────────────

def _predict_one(bundle: Dict, row: Dict[str, float]) -> tuple[float, float, float]:
    """
    Run point + CI prediction for a single feature row.
    Returns (point, lower, upper) in RM/MWh.
    """
    feat_cols  = bundle.get("feature_cols", FEATURE_COLUMNS)
    feat_present = [c for c in feat_cols if c in row]

    # Build DataFrame with all expected columns; fill any missing with 0
    df = pd.DataFrame([row])
    for col in feat_cols:
        if col not in df.columns:
            df[col] = 0.0
    X = df[feat_cols].values.astype(np.float32)

    point_model = bundle["point_model"]
    lower_model = bundle.get("lower_model")
    upper_model = bundle.get("upper_model")
    backend     = bundle.get("backend", "randomforest")

    y_pt = float(point_model.predict(X)[0])

    if backend in ("lightgbm", "xgboost") and lower_model and upper_model:
        y_lo = float(lower_model.predict(X)[0])
        y_hi = float(upper_model.predict(X)[0])
        y_lo = min(y_lo, y_pt)
        y_hi = max(y_hi, y_pt)
    else:
        # RandomForest: percentile of tree predictions
        tree_preds = np.array([t.predict(X)[0] for t in point_model.estimators_])
        y_lo = float(np.percentile(tree_preds, 10))
        y_hi = float(np.percentile(tree_preds, 90))

    return y_pt, y_lo, y_hi


def _get_top_drivers(horizon: str, n: int = 5) -> List[Dict]:
    """Return top-n feature importances for the given horizon."""
    fi = _feature_importance.get(horizon, [])
    # Lazy-load if not yet populated
    if not fi and not _feature_importance:
        fi_path = _model_dir() / "feature_importance.json"
        if fi_path.exists():
            _feature_importance.update(
                json.loads(fi_path.read_text(encoding="utf-8"))
            )
        fi = _feature_importance.get(horizon, [])
    return fi[:n]


def _model_meta(horizon: str, bundle: Dict) -> tuple[str, str]:
    """Return (model_name, model_version) strings for the response."""
    registered = os.environ.get(f"AZUREML_MODEL_NAME_{horizon.upper()}", "")
    version     = os.environ.get(f"AZUREML_MODEL_VERSION_{horizon.upper()}", "local")
    if not registered:
        registered = f"smp-forecast-automl-{horizon}"
    return registered, version


# ─── Core scoring logic ───────────────────────────────────────────────────────

def _score_request(req: Dict) -> Dict[str, Any]:
    """
    Core scoring function shared between AML mode and FastAPI mode.
    Returns a structured response dict.
    """
    warnings: List[str] = []
    horizon = req.get("horizon", "1d")

    if horizon not in VALID_HORIZONS:
        return {
            "error": f"Invalid horizon '{horizon}'. Must be one of {VALID_HORIZONS}."
        }

    bundle = _lazy_load(horizon)
    if bundle is None:
        return {
            "error": f"Model bundle for horizon '{horizon}' not found. "
                     f"Run ml/train_baseline_model.py first.",
        }

    # Build feature row
    try:
        row = _build_feature_row(req)
    except (ValueError, TypeError) as exc:
        return {"error": f"Feature construction failed: {exc}"}

    # Predict
    try:
        y_pt, y_lo, y_hi = _predict_one(bundle, row)
    except Exception as exc:
        return {"error": f"Prediction failed: {exc}"}

    # Clamp to physically plausible range (0–1800 RM/MWh for Malaysian market)
    y_pt = float(np.clip(y_pt, 0, 1800))
    y_lo = float(np.clip(y_lo, 0, y_pt))
    y_hi = float(np.clip(y_hi, y_pt, 1800))

    if y_pt > 900:
        warnings.append("Predicted SMP exceeds 900 RM/MWh — possible scarcity event.")

    top_drivers = _get_top_drivers(horizon)
    model_name, model_version = _model_meta(horizon, bundle)

    return {
        "timestamp":     datetime.now(tz=timezone.utc).astimezone().isoformat(),
        "horizon":       horizon,
        "predicted_smp": round(y_pt, 2),
        "ci_lower":      round(y_lo, 2),
        "ci_upper":      round(y_hi, 2),
        "ci_pct":        "10-90",
        "top_drivers":   top_drivers,
        "model_name":    model_name,
        "model_version": model_version,
        "backend":       bundle.get("backend", "unknown"),
        "warnings":      warnings,
    }


# ─── AML scoring entry point ──────────────────────────────────────────────────

def run(raw_data: str) -> str:
    """
    Entry point called by the Azure ML inference server for each request.
    Accepts a JSON string, returns a JSON string.
    Accepts both single-request dicts and batched lists.
    """
    try:
        payload = json.loads(raw_data)
    except json.JSONDecodeError as exc:
        return json.dumps({"error": f"Invalid JSON: {exc}"})

    # Support batch: list of requests
    if isinstance(payload, list):
        return json.dumps([_score_request(r) for r in payload])

    # Single request — also accept the AML standard wrapper
    if "input_data" in payload:
        inner = payload["input_data"]
        if isinstance(inner, dict) and "columns" in inner and "data" in inner:
            # Tabular format: unwrap into individual dicts
            cols = inner["columns"]
            rows = inner["data"]
            results = [_score_request(dict(zip(cols, r))) for r in rows]
            return json.dumps(results if len(results) > 1 else results[0])
        payload = inner

    return json.dumps(_score_request(payload))


# ─── FastAPI local server ─────────────────────────────────────────────────────

def _make_app():
    try:
        from fastapi import FastAPI, HTTPException
        from fastapi.middleware.cors import CORSMiddleware
        from pydantic import BaseModel
    except ImportError:
        raise ImportError("pip install fastapi uvicorn pydantic")

    app = FastAPI(
        title="SMP Forecast IQ — Local Model Server",
        description=(
            "Local fallback REST server serving the trained RandomForest/LightGBM "
            "model bundles from ml/artifacts/. "
            "Exposes the same API contract as the Azure ML managed endpoint."
        ),
        version="1.0.0",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["POST", "GET"],
        allow_headers=["*"],
    )

    class ScoreRequest(BaseModel):
        horizon: str = "1d"
        demand_mw: float = 16000.0
        available_capacity_mw: Optional[float] = None
        gas_generation_mw: Optional[float] = None
        coal_generation_mw: Optional[float] = None
        hydro_generation_mw: Optional[float] = None
        solar_generation_mw: Optional[float] = None
        gas_price_index: float = 100.0
        coal_price_index: float = 100.0
        oil_price_index: float = 100.0
        temperature_proxy: float = 29.0
        rainfall_proxy: float = 5.0
        smp_lag_1: Optional[float] = None
        smp_lag_24: Optional[float] = None
        smp_lag_48: Optional[float] = None
        smp_lag_168: Optional[float] = None
        scenario_adjustments: Optional[Dict[str, float]] = None

    @app.get("/health")
    def health():
        return {
            "status": "ok",
            "models_loaded": list(_models.keys()),
            "artifacts_dir": str(_model_dir()),
        }

    @app.post("/score")
    def score(req: ScoreRequest):
        result = _score_request(req.model_dump())
        if "error" in result:
            raise HTTPException(status_code=400, detail=result["error"])
        return result

    @app.post("/score/batch")
    def score_batch(requests: List[ScoreRequest]):
        return [_score_request(r.model_dump()) for r in requests]

    @app.get("/models")
    def list_models():
        info = {}
        for h, bundle in _models.items():
            info[h] = {
                "horizon":      h,
                "backend":      bundle.get("backend"),
                "feature_cols": len(bundle.get("feature_cols", [])),
                "split_info":   bundle.get("split_info", {}),
            }
        return {"models": info}

    return app


# ─── CLI ──────────────────────────────────────────────────────────────────────

def main() -> int:
    ap = argparse.ArgumentParser(
        description=(
            "Start the local SMP Forecast scoring server (FastAPI). "
            "For Azure ML, this file is used as the scoring script (init + run)."
        )
    )
    ap.add_argument("--serve", action="store_true",
                    help="Start local FastAPI server (default port: 8000)")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--horizons", nargs="+", default=list(VALID_HORIZONS),
                    help="Pre-load model bundles for these horizons")
    ap.add_argument("--test", metavar="HORIZON",
                    help="Run a quick test prediction and print output")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    # Pre-load requested bundles
    for h in args.horizons:
        _lazy_load(h)
    _feature_importance.update(_load_feature_importance(_model_dir()))

    if args.test:
        horizon = args.test
        log.info("Test prediction — horizon=%s", horizon)
        result = _score_request({
            "horizon":      horizon,
            "demand_mw":    18000,
            "smp_lag_1":    180.0,
            "gas_price_index":  105.0,
            "coal_price_index": 98.0,
        })
        print(json.dumps(result, indent=2))
        return 0 if "error" not in result else 1

    if args.serve or True:   # default action is to serve
        try:
            import uvicorn
        except ImportError:
            log.error("pip install uvicorn fastapi pydantic")
            return 1
        app = _make_app()
        log.info("Starting local scoring server on http://%s:%d", args.host, args.port)
        log.info("  POST /score        — single prediction")
        log.info("  POST /score/batch  — batch predictions")
        log.info("  GET  /models       — loaded model info")
        log.info("  GET  /health       — liveness check")
        uvicorn.run(app, host=args.host, port=args.port, log_level="warning")
    return 0


# Expose FastAPI app at module level for uvicorn import
try:
    init()
    app = _make_app()
except Exception:
    # Silently skip if FastAPI or models not available (AML-only mode)
    pass


if __name__ == "__main__":
    sys.exit(main())
