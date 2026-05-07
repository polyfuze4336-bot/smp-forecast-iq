"""
train_automl_azureml.py — Azure ML AutoML time-series forecasting for Malaysia NEM SMP

Trains four separate AutoML forecasting models (one per horizon) using Azure ML SDK v2.
Each job uses the AutoML time-series forecasting task, which searches over LightGBM,
XGBoost, TCNForecaster, Prophet, ARIMA, ElasticNet, etc.

Horizon periods (auto-detected from data frequency):
  Freq   | 1d  | 7d  | 30d  | 90d
  -------|-----|-----|------|------
  30-min | 48  | 336 | 1440 | 4320
  hourly | 24  | 168 |  720 | 2160

  Note: Azure ML AutoML recommends forecast_horizon ≤ 1000.
  For 30d/90d at 30-min resolution the script will warn and suggest --aggregate-hourly.

SDK v2 prerequisites:
    pip install azure-ai-ml>=1.16.0 azure-identity>=1.16.0

Environment variables required (see docs/azureml-setup.md):
    AZURE_SUBSCRIPTION_ID
    AZURE_RESOURCE_GROUP
    AZURE_ML_WORKSPACE
    AZURE_ML_COMPUTE         (optional, default: cpu-cluster-4)
    AZURE_REGION             (optional, default: eastasia)

Fallback behaviour:
    If Azure ML is not configured, the script prints setup instructions and then
    calls the local train_baseline_model.py pipeline so the demo always produces output.

Usage:
    python ml/train_automl_azureml.py
    python ml/train_automl_azureml.py --horizons 1d 7d --timeout 60
    python ml/train_automl_azureml.py --aggregate-hourly --register
    python ml/train_automl_azureml.py --dry-run          # validate config only, no submit
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger(__name__)

PROJECT_ROOT   = Path(__file__).parent.parent
DEFAULT_INPUT  = PROJECT_ROOT / "data" / "curated" / "smp_training_dataset.parquet"
ARTIFACTS_DIR  = PROJECT_ROOT / "ml" / "artifacts"

# ─── Target / column names ────────────────────────────────────────────────────

TARGET_COL    = "smp_rm_per_mwh"
TIME_COL      = "timestamp"

# Columns produced by feature_engineering.py that are useful as exogenous inputs
# (known-at-predict-time calendar features, plus lagged market signals)
EXOGENOUS_COLS: List[str] = [
    "hour", "day_of_week", "month",
    "is_weekend", "is_public_holiday", "peak_period",
    "hour_sin", "hour_cos", "dow_sin", "dow_cos", "mon_sin", "mon_cos",
    "coal_price_index", "gas_price_index", "oil_price_index", "fuel_pressure",
    "temperature_proxy", "rainfall_proxy",
]

# These cannot be known at inference time for a future period → excluded
_EXCLUDE_COLS: List[str] = [
    c for c in [] if True  # horizon_* columns stripped below
]

# ─── Horizon definitions ──────────────────────────────────────────────────────

# Max horizon recommended by AzureML AutoML docs
_AUTOML_HORIZON_WARN = 1000

HORIZON_PERIODS: Dict[str, Dict[str, int]] = {
    "30min": {"1d": 48,  "7d": 336,  "30d": 1440, "90d": 4320},
    "1h":    {"1d": 24,  "7d": 168,  "30d": 720,  "90d": 2160},
}
# pandas frequency alias used in set_forecast_settings
FREQ_ALIAS: Dict[str, str] = {"30min": "30T", "1h": "H"}

# ─── Allowed AutoML algorithms for time-series ────────────────────────────────

ALLOWED_ALGORITHMS: List[str] = [
    "LightGBM",
    "XGBoostRegressor",
    "RandomForest",
    "ElasticNet",
    "GradientBoosting",
    "ExtremeRandomTrees",
    "Prophet",
]

# ─── Environment variable loading ─────────────────────────────────────────────

def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()

SUBSCRIPTION_ID = _env("AZURE_SUBSCRIPTION_ID")
RESOURCE_GROUP  = _env("AZURE_RESOURCE_GROUP",  "smp-forecast-iq-rg")
WORKSPACE_NAME  = _env("AZURE_ML_WORKSPACE",    "smp-forecast-ml")
COMPUTE_CLUSTER = _env("AZURE_ML_COMPUTE",      "cpu-cluster-4")
REGION          = _env("AZURE_REGION",          "eastasia")
CLUSTER_VM_SIZE = _env("AZURE_ML_COMPUTE_SIZE", "Standard_DS3_v2")


# ─── Preflight check ──────────────────────────────────────────────────────────

def check_azureml_configured() -> Tuple[bool, List[str]]:
    """
    Return (is_ready, list_of_missing_items).
    Checks: SDK presence + required env vars.
    """
    missing: List[str] = []

    # SDK check
    for pkg in ("azure.ai.ml", "azure.identity"):
        try:
            __import__(pkg)
        except ImportError:
            missing.append(f"pip package '{pkg}' not installed")

    # Env var check
    for var in ("AZURE_SUBSCRIPTION_ID", "AZURE_RESOURCE_GROUP", "AZURE_ML_WORKSPACE"):
        if not os.environ.get(var, "").strip():
            missing.append(f"env var {var} not set")

    return len(missing) == 0, missing


def print_setup_instructions(missing: List[str]) -> None:
    log.warning("Azure ML is not configured. Reason(s):")
    for item in missing:
        log.warning("  • %s", item)
    log.info("")
    log.info("Quick setup:")
    log.info("  1. pip install azure-ai-ml>=1.16.0 azure-identity>=1.16.0")
    log.info("  2. az login  # or set AZURE_CLIENT_ID/SECRET/TENANT for service principal")
    log.info("  3. export AZURE_SUBSCRIPTION_ID=<your-subscription-id>")
    log.info("  4. export AZURE_RESOURCE_GROUP=<your-rg>")
    log.info("  5. export AZURE_ML_WORKSPACE=<your-workspace-name>")
    log.info("  See docs/azureml-setup.md for full instructions.")


# ─── Data helpers ─────────────────────────────────────────────────────────────

def load_training_data(path: Path) -> pd.DataFrame:
    df = pd.read_parquet(path) if path.suffix == ".parquet" else pd.read_csv(path)
    df[TIME_COL] = pd.to_datetime(df[TIME_COL], errors="coerce")
    df = df.sort_values(TIME_COL).reset_index(drop=True)
    log.info("Training data: %s rows × %d cols  [%s → %s]",
             f"{len(df):,}", len(df.columns),
             df[TIME_COL].min().date(), df[TIME_COL].max().date())
    return df


def detect_freq(df: pd.DataFrame) -> Tuple[str, str]:
    """
    Return (freq_key, pandas_alias): ("30min", "30T") or ("1h", "H").
    """
    ts = df[TIME_COL].dropna().sort_values()
    median_sec = ts.diff().dropna().dt.total_seconds().median()
    if median_sec <= 1_801:
        return "30min", "30T"
    return "1h", "H"


def prepare_automl_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    """
    Strip horizon_* columns and any columns with all-NaN.
    Keep: timestamp, smp_rm_per_mwh, exogenous features that exist in the dataset.
    """
    drop_cols = [c for c in df.columns
                 if c.startswith("horizon_")
                 or c in ("smp_lag_1", "smp_lag_24", "smp_lag_48", "smp_lag_168",
                           "demand_lag_1", "demand_lag_24",
                           "smp_roll_avg_24p", "smp_roll_avg_7d",
                           "smp_roll_std_24p", "smp_roll_std_7d",
                           "demand_roll_avg_24p", "demand_roll_avg_7d")]
    df = df.drop(columns=[c for c in drop_cols if c in df.columns], errors="ignore")
    # Drop fully-null columns
    df = df.dropna(axis=1, how="all")
    return df


def aggregate_to_hourly(df: pd.DataFrame) -> pd.DataFrame:
    """
    Resample 30-min data to hourly by averaging numeric columns and
    forward-filling boolean/integer flags.
    """
    log.info("Aggregating 30-min data → hourly for long-horizon jobs...")
    df = df.set_index(TIME_COL)
    numeric = df.select_dtypes(include="number").resample("1H").mean()
    df_h = numeric.reset_index()
    df_h = df_h.sort_values(TIME_COL).reset_index(drop=True)
    log.info("Hourly shape: %s rows × %d cols", f"{len(df_h):,}", len(df_h.columns))
    return df_h


def write_mltable(df: pd.DataFrame, out_dir: Path) -> Path:
    """
    Write a parquet file + MLTable yaml to out_dir.
    Returns the directory path (suitable for Data asset upload).
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    parquet_path = out_dir / "training_data.parquet"
    df.to_parquet(parquet_path, index=False, engine="pyarrow")

    mltable_yaml = out_dir / "MLTable"
    mltable_yaml.write_text(
        "$schema: https://azuremlschemas.azureedge.net/latest/MLTable.schema.json\n"
        "paths:\n"
        "  - file: ./training_data.parquet\n"
        "transformations:\n"
        "  - read_parquet: {}\n",
        encoding="utf-8",
    )
    log.debug("MLTable written to: %s", out_dir)
    return out_dir


# ─── Azure ML client ──────────────────────────────────────────────────────────

def get_ml_client():
    """
    Return an authenticated MLClient using DefaultAzureCredential.
    Supports: az login, Managed Identity, AZURE_CLIENT_ID/SECRET/TENANT env vars.
    """
    from azure.ai.ml import MLClient
    from azure.identity import DefaultAzureCredential

    return MLClient(
        credential=DefaultAzureCredential(),
        subscription_id=SUBSCRIPTION_ID,
        resource_group_name=RESOURCE_GROUP,
        workspace_name=WORKSPACE_NAME,
    )


# ─── Compute cluster ──────────────────────────────────────────────────────────

def get_or_create_compute(ml_client, cluster_name: str, vm_size: str, dry_run: bool) -> None:
    """Get an existing compute cluster or create it (min=0, max=4 nodes, scale-to-zero)."""
    from azure.ai.ml.entities import AmlCompute
    from azure.core.exceptions import ResourceNotFoundError

    try:
        cluster = ml_client.compute.get(cluster_name)
        log.info("Compute cluster exists: %s  (%s)", cluster_name,
                 getattr(cluster, "size", vm_size))
        return
    except ResourceNotFoundError:
        pass

    log.info("Creating compute cluster: %s  size=%s", cluster_name, vm_size)
    if dry_run:
        log.info("  [DRY-RUN] skipping cluster create")
        return

    cluster = AmlCompute(
        name=cluster_name,
        type="amlcompute",
        size=vm_size,
        min_instances=0,
        max_instances=4,
        idle_time_before_scale_down=300,
        tier="Dedicated",
    )
    ml_client.compute.begin_create_or_update(cluster).result()
    log.info("  Cluster created: %s", cluster_name)


# ─── Data asset registration ──────────────────────────────────────────────────

def register_data_asset(
    ml_client,
    mltable_dir: Path,
    asset_name: str,
    description: str,
    dry_run: bool,
) -> str:
    """
    Register a local MLTable folder as a versioned AzureML data asset (MLTable type).
    Returns the asset id string: azureml:<name>:<version>.
    """
    from azure.ai.ml.entities import Data
    from azure.ai.ml.constants import AssetTypes

    if dry_run:
        log.info("  [DRY-RUN] would register data asset: %s", asset_name)
        return f"azureml:{asset_name}:1"

    data_asset = Data(
        path=str(mltable_dir),
        type=AssetTypes.MLTABLE,
        name=asset_name,
        description=description,
    )
    log.info("Registering data asset: %s ...", asset_name)
    registered = ml_client.data.create_or_update(data_asset)
    asset_id   = f"azureml:{registered.name}:{registered.version}"
    log.info("  Data asset: %s", asset_id)
    return asset_id


# ─── AutoML forecasting job ───────────────────────────────────────────────────

def create_forecasting_job(
    ml_client,
    asset_id: str,
    horizon_key: str,
    horizon_periods: int,
    freq_alias: str,
    experiment_name: str,
    compute_name: str,
    timeout_minutes: int,
    dry_run: bool,
):
    """
    Build and submit one AutoML time-series forecasting job for a single horizon.

    The job uses:
      - task: time_series_forecasting  (not regression)
      - primary metric: NormalizedRootMeanSquaredError
      - n_cross_validations: auto (rolling-origin CV)
      - enable_model_explainability: True
      - Allowed algorithms: LightGBM, XGBoostRegressor, RandomForest, Prophet, ...
    """
    from azure.ai.ml import automl, Input
    from azure.ai.ml.constants import AssetTypes

    training_input = Input(type=AssetTypes.MLTABLE, path=asset_id)

    job_experiment = f"{experiment_name}-{horizon_key}"
    log.info("  Building forecasting job: %s  horizon=%d  freq=%s",
             job_experiment, horizon_periods, freq_alias)

    forecasting_job = automl.forecasting(
        compute=compute_name,
        experiment_name=job_experiment,
        training_data=training_input,
        target_column_name=TARGET_COL,
        primary_metric="NormalizedRootMeanSquaredError",
        n_cross_validations="auto",
        enable_model_explainability=True,
    )

    forecasting_job.set_forecast_settings(
        time_column_name=TIME_COL,
        forecast_horizon=horizon_periods,
        frequency=freq_alias,
        # time_series_id_column_names is omitted — single time series
        cv_step_size="auto",
        target_lags="auto",
        target_rolling_window_size="auto",
    )

    forecasting_job.set_limits(
        timeout_minutes=timeout_minutes,
        trial_timeout_minutes=max(20, timeout_minutes // 6),
        max_trials=20,
        max_concurrent_trials=4,
        enable_early_termination=True,
    )

    forecasting_job.set_training(
        allowed_training_algorithms=ALLOWED_ALGORITHMS,
        enable_stack_ensemble=True,
        enable_vote_ensemble=True,
    )

    if dry_run:
        log.info("  [DRY-RUN] job config built for horizon %s — not submitted", horizon_key)
        return None

    submitted = ml_client.jobs.create_or_update(forecasting_job)
    log.info("  Job submitted: %s", submitted.name)
    log.info("  Studio URL:    %s", submitted.studio_url)
    return submitted


# ─── Model registration ───────────────────────────────────────────────────────

def wait_and_register_model(
    ml_client,
    submitted_job,
    horizon_key: str,
    model_name: str,
) -> Optional[str]:
    """
    Stream job logs until completion, then register the best child run's model.
    Returns the registered model ID, or None on failure.
    """
    from azure.ai.ml.entities import Model
    from azure.ai.ml.constants import AssetTypes

    job_name = submitted_job.name
    log.info("Waiting for job %s to complete...", job_name)
    try:
        ml_client.jobs.stream(job_name)
    except Exception as exc:
        log.warning("  Stream error (non-fatal): %s", exc)

    # Refresh job state
    completed_job = ml_client.jobs.get(job_name)
    status = getattr(completed_job, "status", "Unknown")
    log.info("  Job status: %s", status)

    if status not in ("Completed", "Finished"):
        log.error("  Job did not complete successfully (status=%s). "
                  "Cannot register model.", status)
        return None

    # Find the best child run by querying child jobs
    best_child_name: Optional[str] = None
    try:
        child_jobs = list(ml_client.jobs.list(parent_job_name=job_name))
        if child_jobs:
            # The child with the tag 'best_child_run_id' is what we want
            for c in child_jobs:
                props = getattr(c, "properties", {}) or {}
                if props.get("azureml.isBestRun", "false").lower() == "true":
                    best_child_name = c.name
                    break
            if best_child_name is None:
                # Fallback: pick the first completed child
                for c in child_jobs:
                    if getattr(c, "status", "") in ("Completed", "Finished"):
                        best_child_name = c.name
                        break
    except Exception as exc:
        log.warning("  Could not enumerate child jobs: %s", exc)

    # Build the MLflow model path from the parent job outputs
    if best_child_name:
        model_path = f"azureml://jobs/{best_child_name}/outputs/mlflow_model_folder"
    else:
        model_path = f"azureml://jobs/{job_name}/outputs/mlflow_model_folder"

    versioned_name = f"{model_name}-{horizon_key}"
    tags = {
        "horizon":     horizon_key,
        "source_job":  job_name,
        "target_col":  TARGET_COL,
        "trained_at":  datetime.now(tz=timezone.utc).isoformat(),
    }

    try:
        model = Model(
            path=model_path,
            name=versioned_name,
            description=f"AutoML best model for {horizon_key} Malaysia NEM SMP forecast",
            type=AssetTypes.MLFLOW_MODEL,
            tags=tags,
        )
        registered = ml_client.models.create_or_update(model)
        model_id = f"azureml:{registered.name}:{registered.version}"
        log.info("  Registered model: %s", model_id)
        return model_id
    except Exception as exc:
        log.error("  Model registration failed: %s", exc)
        return None


# ─── Local fallback ───────────────────────────────────────────────────────────

def run_local_fallback(input_path: Path) -> int:
    """
    Run the local RandomForest baseline when Azure ML is not available.
    Imports and calls main() from train_baseline_model.py directly.
    """
    log.info("=" * 60)
    log.info("Falling back to local baseline model (train_baseline_model.py)")
    log.info("=" * 60)

    baseline_script = Path(__file__).parent / "train_baseline_model.py"
    if not baseline_script.exists():
        log.error("  train_baseline_model.py not found — cannot run fallback")
        return 1

    # Run as subprocess to avoid module-level global state collision
    import subprocess
    cmd = [sys.executable, str(baseline_script), "--input", str(input_path)]
    log.info("Running: %s", " ".join(cmd))
    result = subprocess.run(cmd, check=False)
    return result.returncode


# ─── Artifact save helpers ────────────────────────────────────────────────────

def save_submission_report(
    jobs: Dict[str, object],
    registered_models: Dict[str, Optional[str]],
    dry_run: bool,
) -> None:
    """Write a JSON summary of submitted jobs and registered models."""
    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    report = {
        "submitted_at": datetime.now(tz=timezone.utc).isoformat(),
        "dry_run":       dry_run,
        "jobs": {
            k: {
                "name":        getattr(v, "name", None),
                "studio_url":  getattr(v, "studio_url", None),
                "status":      getattr(v, "status", None),
            }
            for k, v in jobs.items() if v is not None
        },
        "registered_models": registered_models,
    }
    path = ARTIFACTS_DIR / "azureml_submission_report.json"
    path.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    log.info("Submission report: %s", path.relative_to(PROJECT_ROOT))


# ─── CLI ──────────────────────────────────────────────────────────────────────

def main() -> int:
    ap = argparse.ArgumentParser(
        description="Submit Azure ML AutoML time-series forecasting jobs for Malaysia NEM SMP",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
examples:
  python ml/train_automl_azureml.py
  python ml/train_automl_azureml.py --horizons 1d 7d --timeout 90
  python ml/train_automl_azureml.py --aggregate-hourly --horizons 30d 90d
  python ml/train_automl_azureml.py --dry-run
  python ml/train_automl_azureml.py --register --wait
        """,
    )
    ap.add_argument("--input", type=Path, default=DEFAULT_INPUT,
                    help="Path to feature-engineered Parquet (default: auto-detect)")
    ap.add_argument("--horizons", nargs="+",
                    choices=["1d", "7d", "30d", "90d"],
                    default=["1d", "7d", "30d", "90d"],
                    help="Horizon(s) to train (default: all four)")
    ap.add_argument("--experiment", default="smp-forecast-automl",
                    help="Azure ML experiment name prefix (default: smp-forecast-automl)")
    ap.add_argument("--compute", default=None,
                    help=f"Compute cluster name (default: {COMPUTE_CLUSTER})")
    ap.add_argument("--vm-size", default=CLUSTER_VM_SIZE,
                    help=f"VM size for new cluster (default: {CLUSTER_VM_SIZE})")
    ap.add_argument("--timeout", type=int, default=120,
                    help="AutoML job timeout in minutes per horizon (default: 120)")
    ap.add_argument("--aggregate-hourly", action="store_true",
                    help="Resample 30-min data to hourly before submitting long-horizon jobs")
    ap.add_argument("--register", action="store_true",
                    help="Register best models after each job completes (implies --wait)")
    ap.add_argument("--wait", action="store_true",
                    help="Stream job logs and wait for completion before next horizon")
    ap.add_argument("--model-name", default="smp-forecast-automl",
                    help="Base name for registered models (appended with -<horizon>)")
    ap.add_argument("--dry-run", action="store_true",
                    help="Validate configuration and build job specs without submitting")
    ap.add_argument("--force-local", action="store_true",
                    help="Skip Azure ML and run local baseline model only")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()

    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)

    compute_name = args.compute or COMPUTE_CLUSTER

    # ── Force local ───────────────────────────────────────────────────────────
    if args.force_local:
        return run_local_fallback(args.input)

    # ── Preflight check ───────────────────────────────────────────────────────
    ready, missing = check_azureml_configured()
    if not ready:
        print_setup_instructions(missing)
        log.info("")
        return run_local_fallback(args.input)

    # ── Load & prepare data ───────────────────────────────────────────────────
    if not args.input.exists():
        log.error("Input not found: %s — run ml/feature_engineering.py first.", args.input)
        return 1

    df = load_training_data(args.input)
    freq_key, freq_alias = detect_freq(df)
    log.info("Data frequency: %s  (alias=%s)", freq_key, freq_alias)

    df_automl = prepare_automl_dataframe(df)
    log.info("AutoML dataset shape: %s rows × %d cols",
             f"{len(df_automl):,}", len(df_automl.columns))

    # ── Connect to workspace ──────────────────────────────────────────────────
    log.info("Connecting to Azure ML workspace: %s/%s", RESOURCE_GROUP, WORKSPACE_NAME)
    try:
        ml_client = get_ml_client()
        ws_info   = ml_client.workspaces.get(WORKSPACE_NAME)
        log.info("  Connected: %s  location=%s", ws_info.name, ws_info.location)
    except Exception as exc:
        log.error("Failed to connect to Azure ML workspace: %s", exc)
        log.info("Falling back to local baseline model...")
        return run_local_fallback(args.input)

    # ── Ensure compute cluster ────────────────────────────────────────────────
    get_or_create_compute(ml_client, compute_name, args.vm_size, args.dry_run)

    # ── Submit jobs per horizon ───────────────────────────────────────────────
    submitted_jobs:     Dict[str, object]           = {}
    registered_models:  Dict[str, Optional[str]]    = {}
    tmp_dirs:           List[Path]                  = []

    for horizon_key in args.horizons:
        horizon_periods = HORIZON_PERIODS[freq_key][horizon_key]

        # Long-horizon warning / hourly aggregation
        use_hourly = args.aggregate_hourly
        if horizon_periods > _AUTOML_HORIZON_WARN and not use_hourly:
            log.warning(
                "Horizon %s = %d periods at %s exceeds the recommended AzureML "
                "AutoML limit of %d. Consider --aggregate-hourly to reduce to %d periods.",
                horizon_key, horizon_periods, freq_key,
                _AUTOML_HORIZON_WARN,
                HORIZON_PERIODS["1h"][horizon_key],
            )

        job_df       = aggregate_to_hourly(df_automl) if use_hourly else df_automl
        job_freq     = "H"     if use_hourly else freq_alias
        job_periods  = HORIZON_PERIODS["1h"][horizon_key] if use_hourly else horizon_periods

        # Write MLTable to a temp dir (cleaned up after submission)
        tmp_dir = Path(tempfile.mkdtemp(prefix=f"smp_automl_{horizon_key}_"))
        tmp_dirs.append(tmp_dir)
        write_mltable(job_df, tmp_dir)

        asset_name = f"smp-forecast-features-{horizon_key}"
        try:
            asset_id = register_data_asset(
                ml_client, tmp_dir,
                asset_name=asset_name,
                description=(
                    f"SMP Forecast IQ — AutoML training features for {horizon_key} horizon. "
                    f"Frequency: {'1h' if use_hourly else freq_key}."
                ),
                dry_run=args.dry_run,
            )
        except Exception as exc:
            log.error("  Data asset registration failed for %s: %s", horizon_key, exc)
            continue

        try:
            job = create_forecasting_job(
                ml_client,
                asset_id=asset_id,
                horizon_key=horizon_key,
                horizon_periods=job_periods,
                freq_alias=job_freq,
                experiment_name=args.experiment,
                compute_name=compute_name,
                timeout_minutes=args.timeout,
                dry_run=args.dry_run,
            )
            submitted_jobs[horizon_key] = job
        except Exception as exc:
            log.error("  Job submission failed for %s: %s", horizon_key, exc)
            continue

        # ── Wait / register (optional) ────────────────────────────────────────
        if (args.wait or args.register) and job is not None:
            model_id = wait_and_register_model(
                ml_client, job, horizon_key, args.model_name
            ) if args.register else None
            registered_models[horizon_key] = model_id

    # ── Cleanup temp dirs ─────────────────────────────────────────────────────
    for d in tmp_dirs:
        shutil.rmtree(d, ignore_errors=True)

    # ── Save report ───────────────────────────────────────────────────────────
    save_submission_report(submitted_jobs, registered_models, args.dry_run)

    # ── Summary ───────────────────────────────────────────────────────────────
    submitted_count = sum(1 for v in submitted_jobs.values() if v is not None)
    log.info("════ Azure ML AutoML Summary ═════════════════════════════════")
    log.info("  Horizons requested : %s", args.horizons)
    log.info("  Jobs submitted     : %d / %d", submitted_count, len(args.horizons))
    log.info("  Dry-run mode       : %s", args.dry_run)
    for key, job in submitted_jobs.items():
        if job is not None and not args.dry_run:
            log.info("  %-4s → %s", key, getattr(job, "studio_url", "—"))
    if not args.register:
        log.info("")
        log.info("  To register best models after jobs complete, re-run with --register --wait")
        log.info("  Or visit Azure ML Studio to register models manually.")

    return 0 if submitted_count > 0 or args.dry_run else 1


if __name__ == "__main__":
    sys.exit(main())
