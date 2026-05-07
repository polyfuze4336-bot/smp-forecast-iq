# â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
# main.py â€” FastAPI application entry point
# â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

from contextlib import asynccontextmanager
from datetime import datetime, timezone

from fastapi import FastAPI, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from config import get_settings
from routers import forecast, data, explain, metrics, demo, ai_explain
from services.model_service import ModelService, get_model_service
from services.explain_service import ExplainService, get_explain_service
from services.ai_explainer import AIExplainer, get_ai_explainer

settings = get_settings()


# â”€â”€â”€ Lifespan â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Pre-load ML models and explain service at startup."""
    # ModelService.load_all() is called inside get_model_service() via lru_cache.
    # Calling it here ensures the cold-start cost happens at boot, not on first request.
    model_svc    = get_model_service()
    explain_svc  = get_explain_service()
    ai_exp       = get_ai_explainer()

    loaded   = model_svc.available_horizons()
    oai_mode = explain_svc._mode

    print(f"[startup] {settings.app_name} v{settings.app_version}")
    print(f"[startup] Model bundles loaded: {loaded}")
    print(f"[startup] Azure OpenAI mode:    {oai_mode}")
    print(f"[startup] AI Explainer mode:    {ai_exp.mode}")
    print(f"[startup] AML endpoint:         {'configured' if settings.azureml_endpoint_url else 'not configured'}")

    yield

    print("[shutdown] Cleaning up resources")


# â”€â”€â”€ App â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description=(
        "SMP Forecast IQ â€” AI-powered Malaysia NEM System Marginal Price forecasting "
        "for SMB electricity buyers. "
        "Provides 1d / 7d / 30d / 90d horizon forecasts with confidence intervals, "
        "what-if scenario analysis, and Azure OpenAI-powered explanations."
    ),
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# â”€â”€â”€ Health â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

@app.get("/health", tags=["system"], summary="API and model health check")
async def health_check(
    model_svc:   ModelService   = Depends(get_model_service),
    explain_svc: ExplainService = Depends(get_explain_service),
):
    """
    Liveness probe.

    Returns:
    - `mode`                  â€” `"local"` (bundles) or `"azureml"` (managed endpoint)
    - `models_loaded`         â€” horizon keys whose bundles are in memory
    - `azure_openai_configured` â€” whether Azure OpenAI is reachable
    - `azure_openai_mode`     â€” `"managed_identity"`, `"api_key"`, or `"offline"`
    """
    mode = "azureml" if settings.azureml_endpoint_url else "local"
    return {
        "status":                  "ok",
        "version":                 settings.app_version,
        "mode":                    mode,
        "models_loaded":           model_svc.available_horizons(),
        "azure_openai_configured": explain_svc.is_configured,
        "azure_openai_mode":       explain_svc._mode,
        "timestamp":               datetime.now(tz=timezone.utc).isoformat(),
    }


# â”€â”€â”€ Routers â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

app.include_router(forecast.router,    prefix="/forecast",    tags=["forecast"])
app.include_router(data.router,        prefix="/data",        tags=["data"])
app.include_router(explain.router,     prefix="/explain",     tags=["explainability"])
app.include_router(ai_explain.router,  prefix="/ai-explain",  tags=["ai-explainer"])
app.include_router(metrics.router,     prefix="/metrics",     tags=["metrics"])
app.include_router(demo.router,        prefix="/demo",        tags=["demo"])


# â”€â”€â”€ Global exception handler â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

@app.exception_handler(Exception)
async def unhandled_exception_handler(request, exc):
    return JSONResponse(
        status_code=500,
        content={"detail": f"Unhandled error: {type(exc).__name__}: {exc}"},
    )
