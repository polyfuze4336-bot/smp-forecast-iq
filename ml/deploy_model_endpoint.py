"""
deploy_model_endpoint.py — Deploy trained SMP model bundles as Azure ML managed online endpoint

Deploys the best trained models (one per forecast horizon) to an Azure ML Managed Online
Endpoint and optionally starts a local FastAPI server as a fallback when Azure ML is not
configured.

────────────────────────────────────────────────────────────────────────────────
Modes
────────────────────────────────────────────────────────────────────────────────
  1. Azure ML Endpoint  (requires Azure ML workspace + SDK)
       - Registers each model bundle as an Azure ML model asset
       - Creates / reuses a ManagedOnlineEndpoint named "smp-forecast-endpoint"
       - Creates deployment "blue" with SKU Standard_DS2_v2 (small demo CPU)
       - Sets 100% traffic to "blue" after deployment
       - Outputs scoring URI + API key to ml/artifacts/deployment_report.json

  2. Local FastAPI Server  (--local-only | fallback when AML not configured)
       - Imports ml/score.py directly (no AML SDK required)
       - Starts uvicorn on 0.0.0.0:8000 (or --port N)
       - POST /score        — single prediction
       - POST /score/batch  — batch predictions
       - GET  /models       — list loaded bundles
       - GET  /health       — liveness check

────────────────────────────────────────────────────────────────────────────────
Prerequisites (Azure ML mode)
────────────────────────────────────────────────────────────────────────────────
  pip install azure-ai-ml azure-identity
  az login  (or set AZURE_CLIENT_ID / AZURE_CLIENT_SECRET / AZURE_TENANT_ID)
  AZURE_SUBSCRIPTION_ID=<sub>
  AZURE_RESOURCE_GROUP=<rg>
  AZURE_ML_WORKSPACE=<ws>

────────────────────────────────────────────────────────────────────────────────
Usage
────────────────────────────────────────────────────────────────────────────────
  # Dry-run (no Azure calls)
  python ml/deploy_model_endpoint.py --dry-run

  # Deploy all horizons to Azure ML endpoint
  python ml/deploy_model_endpoint.py

  # Deploy only 1d + 7d horizons
  python ml/deploy_model_endpoint.py --horizons 1d 7d

  # Local FastAPI server (no Azure)
  python ml/deploy_model_endpoint.py --local-only

  # Local FastAPI on custom port
  python ml/deploy_model_endpoint.py --local-only --port 9000
"""

import argparse
import json
import logging
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger(__name__)

# ─── Paths & Constants ────────────────────────────────────────────────────────

PROJECT_ROOT   = Path(__file__).parent.parent
ML_DIR         = Path(__file__).parent
ARTIFACTS_DIR  = ML_DIR / "artifacts"
SCORE_SCRIPT   = ML_DIR / "score.py"
CONDA_FILE     = ML_DIR / "conda_env.yml"

SUBSCRIPTION_ID = os.environ.get("AZURE_SUBSCRIPTION_ID", "")
RESOURCE_GROUP  = os.environ.get("AZURE_RESOURCE_GROUP",  "smp-forecast-iq-rg")
WORKSPACE_NAME  = os.environ.get("AZURE_ML_WORKSPACE",    "smp-forecast-ml")
ACR_REGISTRY    = os.environ.get("AZURE_ACR_NAME", "")

ENDPOINT_NAME      = "smp-forecast-endpoint"
DEPLOYMENT_NAME    = "blue"
DEMO_INSTANCE_TYPE = "Standard_DS2_v2"   # 2 vCPU, 7 GB — smallest certified CPU SKU
INSTANCE_COUNT     = 1

VALID_HORIZONS  = ("1d", "7d", "30d", "90d")
MODEL_PREFIX    = "smp-forecast"         # model asset name root: smp-forecast-1d etc.

# ─── Azure ML availability check ─────────────────────────────────────────────

def check_azureml_configured() -> Tuple[bool, List[str]]:
    """
    Return (is_ready, missing_list).
    is_ready = True only when SDK + all env vars are present.
    """
    missing: List[str] = []

    # SDK check
    try:
        import azure.ai.ml  # noqa: F401
        import azure.identity  # noqa: F401
    except ImportError:
        missing.append("SDK: pip install azure-ai-ml azure-identity")

    # Required env vars
    for var in ("AZURE_SUBSCRIPTION_ID", "AZURE_RESOURCE_GROUP", "AZURE_ML_WORKSPACE"):
        if not os.environ.get(var):
            missing.append(f"env var {var}")

    return (len(missing) == 0), missing


def print_setup_guide() -> None:
    print(
        "\n"
        "===================================================================\n"
        "  Azure ML Endpoint Setup -- SMP Forecast IQ\n"
        "===================================================================\n"
        "\n"
        "  1. Install SDK\n"
        "       pip install azure-ai-ml azure-identity\n"
        "\n"
        "  2. Authenticate\n"
        "       az login\n"
        "       # or set AZURE_CLIENT_ID / AZURE_CLIENT_SECRET / AZURE_TENANT_ID\n"
        "\n"
        "  3. Set environment variables\n"
        "       set AZURE_SUBSCRIPTION_ID=<your-subscription-id>\n"
        "       set AZURE_RESOURCE_GROUP=smp-forecast-iq-rg\n"
        "       set AZURE_ML_WORKSPACE=smp-forecast-ml\n"
        "\n"
        "  4. Train models first (if not already done)\n"
        "       python ml/train_baseline_model.py\n"
        "\n"
        "  5. Deploy\n"
        "       python ml/deploy_model_endpoint.py\n"
        "\n"
        "  6. Use local FastAPI server in the meantime\n"
        "       python ml/deploy_model_endpoint.py --local-only\n"
        "       curl http://localhost:8000/health\n"
    )


# ─── ML Client ───────────────────────────────────────────────────────────────

def get_ml_client():
    from azure.ai.ml import MLClient
    from azure.identity import DefaultAzureCredential

    return MLClient(
        credential=DefaultAzureCredential(),
        subscription_id=SUBSCRIPTION_ID,
        resource_group_name=RESOURCE_GROUP,
        workspace_name=WORKSPACE_NAME,
    )


# ─── Model registration ───────────────────────────────────────────────────────

def register_model(ml_client, horizon: str, dry_run: bool = False) -> Dict:
    """
    Register the local joblib model bundle as an Azure ML model asset.
    Returns {"name": ..., "version": ...}.
    """
    from azure.ai.ml.entities import Model
    from azure.ai.ml.constants import AssetTypes

    bundle_path = ARTIFACTS_DIR / f"model_{horizon}.joblib"
    if not bundle_path.exists():
        raise FileNotFoundError(
            f"Model bundle not found: {bundle_path}\n"
            "Run ml/train_baseline_model.py first."
        )

    model_name = f"{MODEL_PREFIX}-{horizon}"
    description = (
        f"SMP Forecast IQ — {horizon} forecast horizon. "
        "Trained on Malaysia NEM synthetic data. "
        "Backend: RandomForest (fallback from LightGBM/XGBoost)."
    )

    log.info("  Registering model: %s  (path: %s)", model_name, bundle_path)

    if dry_run:
        log.info("  [DRY-RUN] Would register %s", model_name)
        return {"name": model_name, "version": "1"}

    model = Model(
        path=str(bundle_path),
        name=model_name,
        description=description,
        type=AssetTypes.CUSTOM_MODEL,
        tags={"horizon": horizon, "project": "smp-forecast-iq"},
    )
    registered = ml_client.models.create_or_update(model)
    log.info("  Registered: %s  version=%s", registered.name, registered.version)
    return {"name": registered.name, "version": str(registered.version)}


# ─── Endpoint management ──────────────────────────────────────────────────────

def get_or_create_endpoint(ml_client, dry_run: bool = False):
    """Return existing endpoint or create a new one."""
    from azure.ai.ml.entities import ManagedOnlineEndpoint

    if dry_run:
        log.info("[DRY-RUN] Would create endpoint: %s", ENDPOINT_NAME)
        return None

    try:
        ep = ml_client.online_endpoints.get(ENDPOINT_NAME)
        log.info("Endpoint exists: %s  state=%s", ENDPOINT_NAME, ep.provisioning_state)
        return ep
    except Exception:
        log.info("Creating endpoint: %s", ENDPOINT_NAME)
        ep = ManagedOnlineEndpoint(
            name=ENDPOINT_NAME,
            description="SMP Forecast IQ — real-time half-hourly SMP prediction",
            auth_mode="key",
            tags={"project": "smp-forecast-iq", "target": "smp_rm_per_mwh"},
        )
        result = ml_client.online_endpoints.begin_create_or_update(ep).result()
        log.info("Endpoint created: %s", result.provisioning_state)
        return result


# ─── Deployment creation ──────────────────────────────────────────────────────

def _build_environment(ml_client):
    """
    Build (or reuse) an AML inference environment with all required packages.
    Uses CONDA_FILE if it exists, otherwise specifies inline pip dependencies.
    """
    from azure.ai.ml.entities import Environment, BuildContext

    if CONDA_FILE.exists():
        return Environment(
            name="smp-forecast-env",
            description="SMP Forecast IQ inference environment",
            conda_file=str(CONDA_FILE),
            image="mcr.microsoft.com/azureml/openmpi4.1.0-ubuntu20.04:latest",
        )

    # Minimal inline pip environment — no conda file required
    pip_packages = [
        "scikit-learn>=1.3.2",
        "joblib>=1.4.0",
        "numpy>=1.26.0",
        "pandas>=2.2.0",
        "fastapi>=0.111.0",
        "uvicorn>=0.29.0",
        "pydantic>=2.7.0",
    ]
    conda_content = (
        "channels:\n  - conda-forge\n  - defaults\n"
        "dependencies:\n  - python=3.11\n  - pip\n  - pip:\n"
        + "".join(f"    - {p}\n" for p in pip_packages)
    )
    # Write a temporary conda file next to score.py
    tmp_conda = ML_DIR / "_tmp_conda_env.yml"
    tmp_conda.write_text(conda_content, encoding="utf-8")
    log.info("Wrote temporary conda env: %s", tmp_conda)
    return Environment(
        name="smp-forecast-env",
        description="SMP Forecast IQ inference environment (auto-generated)",
        conda_file=str(tmp_conda),
        image="mcr.microsoft.com/azureml/openmpi4.1.0-ubuntu20.04:latest",
    )


def create_blue_deployment(
    ml_client,
    model_name: str,
    model_version: str,
    dry_run: bool = False,
):
    """
    Create the 'blue' deployment under smp-forecast-endpoint.
    SKU: Standard_DS2_v2 (2 vCPU / 7 GB) — suitable for demo workloads.
    """
    from azure.ai.ml.entities import (
        ManagedOnlineDeployment,
        CodeConfiguration,
    )

    if dry_run:
        log.info(
            "[DRY-RUN] Would deploy: endpoint=%s  deployment=%s  model=%s:%s  sku=%s  instances=%d",
            ENDPOINT_NAME, DEPLOYMENT_NAME, model_name, model_version,
            DEMO_INSTANCE_TYPE, INSTANCE_COUNT,
        )
        return None

    env = _build_environment(ml_client)

    deployment = ManagedOnlineDeployment(
        name=DEPLOYMENT_NAME,
        endpoint_name=ENDPOINT_NAME,
        model=f"{model_name}:{model_version}",
        environment=env,
        code_configuration=CodeConfiguration(
            code=str(ML_DIR),            # upload the whole ml/ directory
            scoring_script="score.py",
        ),
        instance_type=DEMO_INSTANCE_TYPE,
        instance_count=INSTANCE_COUNT,
        environment_variables={
            # score.py reads these to label responses with model metadata
            "AZUREML_MODEL_NAME_1D":  f"{MODEL_PREFIX}-1d",
            "AZUREML_MODEL_NAME_7D":  f"{MODEL_PREFIX}-7d",
            "AZUREML_MODEL_NAME_30D": f"{MODEL_PREFIX}-30d",
            "AZUREML_MODEL_NAME_90D": f"{MODEL_PREFIX}-90d",
        },
        description=(
            "Blue deployment — all four forecast horizons (1d / 7d / 30d / 90d). "
            f"SKU: {DEMO_INSTANCE_TYPE}"
        ),
        tags={"deployment": DEPLOYMENT_NAME, "project": "smp-forecast-iq"},
    )

    log.info(
        "Creating deployment '%s' on endpoint '%s'  (SKU: %s x %d) ...",
        DEPLOYMENT_NAME, ENDPOINT_NAME, DEMO_INSTANCE_TYPE, INSTANCE_COUNT,
    )
    log.info("This typically takes 5–10 minutes.")
    result = ml_client.online_deployments.begin_create_or_update(deployment).result()
    log.info("Deployment ready: %s", result.provisioning_state)
    return result


# ─── Traffic routing ──────────────────────────────────────────────────────────

def set_traffic_blue_100(ml_client, dry_run: bool = False) -> None:
    """Route 100% of traffic to the 'blue' deployment."""
    if dry_run:
        log.info("[DRY-RUN] Would set traffic: {blue: 100}")
        return
    ep = ml_client.online_endpoints.get(ENDPOINT_NAME)
    ep.traffic = {DEPLOYMENT_NAME: 100}
    ml_client.online_endpoints.begin_create_or_update(ep).result()
    log.info("Traffic set: {%s: 100%%}", DEPLOYMENT_NAME)


# ─── Endpoint details ─────────────────────────────────────────────────────────

def get_endpoint_details(ml_client) -> Dict:
    """Return scoring URI + primary key."""
    ep   = ml_client.online_endpoints.get(ENDPOINT_NAME)
    keys = ml_client.online_endpoints.get_keys(ENDPOINT_NAME)
    return {
        "scoring_uri": ep.scoring_uri,
        "swagger_uri": ep.openapi_uri,
        "primary_key": keys.primary_key,
    }


# ─── Smoke test ───────────────────────────────────────────────────────────────

def run_smoke_test(ml_client) -> bool:
    """
    Send a minimal request to the deployed endpoint and verify the response
    contains the expected fields.
    """
    import json

    payload = json.dumps({
        "horizon": "1d",
        "demand_mw": 18000,
        "available_capacity_mw": 24000,
        "gas_generation_mw": 7000,
        "coal_generation_mw": 6000,
        "hydro_generation_mw": 2500,
        "solar_generation_mw": 800,
        "gas_price_index": 105.0,
        "coal_price_index": 98.0,
        "oil_price_index": 110.0,
        "smp_lag_1": 180.0,
    })

    # Write to temp file for AML invoke
    tmp = ARTIFACTS_DIR / "_smoke_test_payload.json"
    tmp.write_text(payload, encoding="utf-8")

    log.info("Running smoke test on endpoint: %s", ENDPOINT_NAME)
    try:
        response = ml_client.online_endpoints.invoke(
            endpoint_name=ENDPOINT_NAME,
            deployment_name=DEPLOYMENT_NAME,
            request_file=str(tmp),
        )
        result = json.loads(response)
        expected_keys = ("predicted_smp", "ci_lower", "ci_upper", "horizon")
        if all(k in result for k in expected_keys):
            log.info("  Smoke test PASSED  predicted_smp=%.2f", result["predicted_smp"])
            return True
        log.error("  Smoke test FAILED — missing keys in response: %s", result)
        return False
    except Exception as exc:
        log.error("  Smoke test FAILED: %s", exc)
        return False
    finally:
        if tmp.exists():
            tmp.unlink()


# ─── Deployment report ────────────────────────────────────────────────────────

def save_deployment_report(
    model_map: Dict[str, Dict],
    endpoint_details: Optional[Dict],
    mode: str,
    horizons: List[str],
) -> Path:
    """
    Write ml/artifacts/deployment_report.json with all deployment metadata.
    Masks the primary API key in the saved report.
    """
    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    report = {
        "created_at":    datetime.now(tz=timezone.utc).isoformat(),
        "mode":          mode,
        "endpoint_name": ENDPOINT_NAME,
        "deployment_name": DEPLOYMENT_NAME,
        "horizons":      horizons,
        "models":        model_map,
        "endpoint": {
            "scoring_uri": (endpoint_details or {}).get("scoring_uri", ""),
            "swagger_uri": (endpoint_details or {}).get("swagger_uri", ""),
            "primary_key": "***REDACTED***",  # never write keys to disk
        } if endpoint_details else None,
        "local_server": {
            "base_url": "http://localhost:8000",
            "endpoints": {
                "score":        "POST /score",
                "score_batch":  "POST /score/batch",
                "models":       "GET /models",
                "health":       "GET /health",
            },
        } if mode == "local" else None,
        "request_schema": {
            "horizon":               "1d | 7d | 30d | 90d",
            "demand_mw":             "float",
            "available_capacity_mw": "float (optional)",
            "gas_generation_mw":     "float (optional)",
            "coal_generation_mw":    "float (optional)",
            "hydro_generation_mw":   "float (optional)",
            "solar_generation_mw":   "float (optional)",
            "gas_price_index":       "float (default 100.0)",
            "coal_price_index":      "float (default 100.0)",
            "oil_price_index":       "float (default 100.0)",
            "smp_lag_1":             "float (optional, improves accuracy)",
            "scenario_adjustments":  "{'demand_scale': float, 'fuel_scale': float}",
        },
        "response_schema": {
            "timestamp":      "ISO-8601 with timezone",
            "horizon":        "string",
            "predicted_smp":  "float  (RM/MWh)",
            "ci_lower":       "float  (10th percentile, RM/MWh)",
            "ci_upper":       "float  (90th percentile, RM/MWh)",
            "ci_pct":         "'10-90'",
            "top_drivers":    "[{feature, importance}]  top-5 by training importance",
            "model_name":     "string",
            "model_version":  "string",
            "backend":        "randomforest | lightgbm | xgboost",
            "warnings":       "[]",
        },
    }
    path = ARTIFACTS_DIR / "deployment_report.json"
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    log.info("Deployment report: %s", path)
    return path


# ─── Local FastAPI server mode ────────────────────────────────────────────────

def run_local_server(port: int = 8000, horizons: Optional[List[str]] = None) -> None:
    """
    Start score.py's FastAPI app via uvicorn.
    This is the fallback path when Azure ML is not configured.
    """
    # Verify uvicorn is importable
    try:
        import uvicorn
    except ImportError:
        log.error("fastapi/uvicorn not installed. Run:  pip install fastapi uvicorn pydantic")
        sys.exit(1)

    # Ensure score.py models can be loaded
    if not any((ARTIFACTS_DIR / f"model_{h}.joblib").exists() for h in VALID_HORIZONS):
        log.error(
            "No model bundles found in %s\n"
            "Run:  python ml/train_baseline_model.py",
            ARTIFACTS_DIR,
        )
        sys.exit(1)

    # Add ml/ to path so `import score` works
    sys.path.insert(0, str(ML_DIR))

    import importlib
    score_module = importlib.import_module("score")

    # Pre-load requested horizons
    for h in (horizons or VALID_HORIZONS):
        score_module._lazy_load(h)
    score_module._feature_importance.update(
        score_module._load_feature_importance(score_module._model_dir())
    )

    app = score_module._make_app()

    # Save local deployment report
    model_map = {
        h: {"name": f"{MODEL_PREFIX}-{h}", "version": "local"}
        for h in VALID_HORIZONS
    }
    save_deployment_report(model_map, None, "local", list(VALID_HORIZONS))

    log.info("─" * 60)
    log.info("SMP Forecast IQ — Local Model Server")
    log.info("  POST http://localhost:%d/score", port)
    log.info("  POST http://localhost:%d/score/batch", port)
    log.info("  GET  http://localhost:%d/models", port)
    log.info("  GET  http://localhost:%d/health", port)
    log.info("─" * 60)

    uvicorn.run(app, host="0.0.0.0", port=port, log_level="info")


# ─── Azure ML deploy flow ─────────────────────────────────────────────────────

def deploy_to_azureml(
    horizons: List[str],
    model_version: Optional[str],
    dry_run: bool,
    smoke_test: bool,
) -> Dict[str, Any]:
    """
    Full Azure ML deployment flow:
      register models → create endpoint → create blue deployment →
      set 100% traffic → optional smoke test → save report
    Returns model_map dict.
    """
    ml_client = get_ml_client()
    model_map: Dict[str, Dict] = {}

    # Register model bundles
    log.info("Step 1/4 — Registering %d model bundle(s) ...", len(horizons))
    for h in horizons:
        mv_override = model_version or None
        if mv_override:
            # Use an existing registered model version (e.g., from AutoML run)
            model_map[h] = {"name": f"{MODEL_PREFIX}-{h}", "version": mv_override}
            log.info("  Using pre-registered model: %s v%s", model_map[h]["name"], mv_override)
        else:
            model_map[h] = register_model(ml_client, h, dry_run=dry_run)

    # For the endpoint we need one primary model — use 1d model asset
    primary_horizon = "1d" if "1d" in horizons else horizons[0]
    primary = model_map[primary_horizon]

    # Create/reuse endpoint
    log.info("Step 2/4 — Get or create endpoint '%s' ...", ENDPOINT_NAME)
    get_or_create_endpoint(ml_client, dry_run=dry_run)

    # Create blue deployment with the primary model
    # Note: score.py loads ALL horizon bundles from AZUREML_MODEL_DIR,
    # so we only need one deployment — it serves all 4 horizons.
    log.info("Step 3/4 — Creating deployment '%s' ...", DEPLOYMENT_NAME)
    create_blue_deployment(
        ml_client,
        primary["name"],
        primary["version"],
        dry_run=dry_run,
    )

    # Route 100% traffic
    log.info("Step 4/4 — Setting traffic to 100%% on '%s' ...", DEPLOYMENT_NAME)
    set_traffic_blue_100(ml_client, dry_run=dry_run)

    # Smoke test
    endpoint_details = None
    if not dry_run:
        endpoint_details = get_endpoint_details(ml_client)
        log.info("Endpoint scoring URI: %s", endpoint_details.get("scoring_uri"))
        if smoke_test:
            ok = run_smoke_test(ml_client)
            if not ok:
                log.warning("Smoke test did not pass — deployment may need a few minutes to warm up.")

    # Save report
    save_deployment_report(
        model_map,
        endpoint_details,
        "azureml" if not dry_run else "azureml-dry-run",
        horizons,
    )
    return model_map


# ─── CLI ──────────────────────────────────────────────────────────────────────

def main() -> int:
    ap = argparse.ArgumentParser(
        description=(
            "Deploy SMP Forecast IQ models to Azure ML Managed Online Endpoint "
            "or start a local FastAPI scoring server."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python ml/deploy_model_endpoint.py --dry-run
  python ml/deploy_model_endpoint.py
  python ml/deploy_model_endpoint.py --horizons 1d 7d
  python ml/deploy_model_endpoint.py --local-only
  python ml/deploy_model_endpoint.py --local-only --port 9000
""",
    )
    ap.add_argument(
        "--horizons", nargs="+", default=list(VALID_HORIZONS),
        metavar="H",
        help="Horizon(s) to deploy: 1d 7d 30d 90d  (default: all 4)",
    )
    ap.add_argument(
        "--model-version", default=None, metavar="VER",
        help="Use an existing registered model version instead of re-registering",
    )
    ap.add_argument(
        "--dry-run", action="store_true",
        help="Print what would happen without making any Azure calls",
    )
    ap.add_argument(
        "--local-only", action="store_true",
        help="Skip Azure ML and start a local FastAPI server",
    )
    ap.add_argument(
        "--port", type=int, default=8000,
        help="Port for local FastAPI server (default: 8000)",
    )
    ap.add_argument(
        "--smoke-test", action="store_true",
        help="Run a smoke test against the deployed endpoint after deployment",
    )
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()

    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)

    # Validate horizon inputs
    invalid = [h for h in args.horizons if h not in VALID_HORIZONS]
    if invalid:
        log.error("Invalid horizon(s): %s  Valid: %s", invalid, VALID_HORIZONS)
        return 1

    # ── Local-only mode ──────────────────────────────────────────────────────
    if args.local_only:
        log.info("Local-only mode — skipping Azure ML")
        run_local_server(port=args.port, horizons=args.horizons)
        return 0  # unreachable after uvicorn.run()

    # ── Check Azure ML readiness ──────────────────────────────────────────────
    is_ready, missing = check_azureml_configured()
    if not is_ready:
        log.warning("Azure ML not configured. Missing:")
        for m in missing:
            log.warning("  • %s", m)
        print_setup_guide()
        if args.dry_run:
            # Dry-run: just validate local artifacts and print the deployment plan
            log.info("[DRY-RUN] Validating local model bundles ...")
            found, absent = [], []
            for h in args.horizons:
                p = ARTIFACTS_DIR / f"model_{h}.joblib"
                (found if p.exists() else absent).append(str(p))
            for p in found:
                log.info("  [DRY-RUN] ✓  %s", p)
            for p in absent:
                log.warning("  [DRY-RUN] ✗  MISSING: %s", p)
            log.info(
                "[DRY-RUN] Would deploy: endpoint=%s  deployment=%s  sku=%s x %d  horizons=%s",
                ENDPOINT_NAME, DEPLOYMENT_NAME, DEMO_INSTANCE_TYPE, INSTANCE_COUNT, args.horizons,
            )
            if absent:
                log.error("[DRY-RUN] Missing model bundles — run ml/train_baseline_model.py first")
                return 1
            log.info("[DRY-RUN] All checks passed. Configure Azure ML env vars to deploy for real.")
            return 0
        log.info("Falling back to local FastAPI server ...")
        run_local_server(port=args.port, horizons=args.horizons)
        return 0

    # ── Azure ML deployment ───────────────────────────────────────────────────
    log.info("=== SMP Forecast IQ — Azure ML Deployment ===")
    log.info("  Workspace  : %s / %s / %s", SUBSCRIPTION_ID[:8]+"...", RESOURCE_GROUP, WORKSPACE_NAME)
    log.info("  Endpoint   : %s", ENDPOINT_NAME)
    log.info("  Deployment : %s", DEPLOYMENT_NAME)
    log.info("  SKU        : %s x %d", DEMO_INSTANCE_TYPE, INSTANCE_COUNT)
    log.info("  Horizons   : %s", args.horizons)
    if args.dry_run:
        log.info("  Mode       : DRY-RUN (no Azure calls)")

    try:
        deploy_to_azureml(
            horizons=args.horizons,
            model_version=args.model_version,
            dry_run=args.dry_run,
            smoke_test=args.smoke_test,
        )
    except FileNotFoundError as exc:
        log.error("Missing artifact: %s", exc)
        log.error("Train models first:  python ml/train_baseline_model.py")
        return 1
    except Exception as exc:
        log.error("Azure ML deployment failed: %s", exc)
        if not args.dry_run:
            log.info("Attempting local FastAPI server fallback ...")
            try:
                run_local_server(port=args.port, horizons=args.horizons)
            except SystemExit:
                pass
        return 1

    log.info("✓  Deployment complete. Report: ml/artifacts/deployment_report.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
