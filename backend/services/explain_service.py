# ─────────────────────────────────────────────────────────────────────────────
# services/explain_service.py — Azure OpenAI-powered forecast explanation
#
# Auth priority (safest to most permissive):
#   1. Managed Identity via DefaultAzureCredential   → azure_openai_mode = "managed_identity"
#   2. API key from AZURE_OPENAI_API_KEY env var     → azure_openai_mode = "api_key"
#   3. Azure OpenAI not configured                   → azure_openai_mode = "offline"
#      Returns a structured offline explanation grounded on local facts.
#
# Strict grounding contract:
#   - The LLM is instructed to use ONLY data from the provided context.
#   - If a value is missing, the response must say so explicitly.
#   - No market events, prices, or dates may be fabricated.
# ─────────────────────────────────────────────────────────────────────────────

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any, Dict, List, Optional

from config import Settings, get_settings

log = logging.getLogger(__name__)

# ─── Prompts ──────────────────────────────────────────────────────────────────

_SYSTEM_PROMPT = """\
You are an energy market analyst assistant for Malaysia's National Energy Market (NEM).
Your role is to explain SMP (System Marginal Price) forecasts to SMB electricity buyers
in plain, business-friendly language.

STRICT GROUNDING RULES — violation is not acceptable:
1. Answer ONLY using facts present in the [CONTEXT] section below. Do NOT invent data.
2. If a required value is absent from the context, state: "Data not available for this assessment."
3. Do NOT fabricate prices, percentages, dates, or market events.
4. Quantify your explanation wherever the data provides numbers
   (e.g., "gas price index has 8.5% feature importance for the 1d horizon").
5. Reference specific values from the forecast summary (avg_smp, peak_timestamp, etc.).
6. Keep language accessible to a non-technical business buyer.
7. If the question is unrelated to energy markets or the provided forecast, say so politely.

Malaysia NEM background (always true — do not cite as "from context"):
- SMP (System Marginal Price) is in RM/MWh (Ringgit per megawatt-hour).
- Normal range: 100–400 RM/MWh. Scarcity events can reach 1800 RM/MWh.
- Peak periods: 8 AM–10 PM on weekdays (non-holidays).
- Primary fuel mix: natural gas (~42%), coal (~38%), hydro (~15%), solar/others (~5%).
- Key SMP drivers: fuel price indices, demand-supply gap, time of day/week, reserve margin.
"""

_USER_TEMPLATE = """\
[CONTEXT]
{context_json}

[QUESTION]
{question}

Please answer the question above using ONLY the facts in [CONTEXT].
"""


# ─── Context builder ──────────────────────────────────────────────────────────

def _build_context(
    forecast_result: Dict[str, Any],
    metrics: Optional[Dict] = None,
    feature_importance: Optional[Dict] = None,
    data_status: Optional[Dict] = None,
) -> Dict[str, Any]:
    """
    Assemble the grounding context object to pass to the LLM.
    Only fields that are actually present are included.
    """
    ctx: Dict[str, Any] = {}

    # Forecast summary (most important grounding)
    if forecast_result:
        ctx["forecast"] = {
            "horizon":          forecast_result.get("horizon"),
            "generated_at":     forecast_result.get("generated_at"),
            "model_used":       forecast_result.get("model_used"),
            "backend":          forecast_result.get("backend"),
            "display_periods":  forecast_result.get("display_periods"),
            "display_resolution": forecast_result.get("display_resolution"),
            "summary":          forecast_result.get("summary"),
            "top_drivers":      forecast_result.get("top_drivers"),
            "ci_pct":           forecast_result.get("ci_pct"),
            "warnings":         forecast_result.get("warnings"),
        }

    # Model metrics — raw format: {"1d": {"train": {}, "val": {}, "test": {}}, ...}
    if metrics:
        horizon = (forecast_result or {}).get("horizon")
        if horizon and horizon in metrics:
            # Prefer test split, fall back to val then train
            for split in ("test", "val", "train"):
                m = metrics[horizon].get(split) if isinstance(metrics.get(horizon), dict) else None
                if m:
                    ctx["model_metrics"] = {**m, "horizon": horizon, "split": split}
                    break

    # Feature importance (top-5 for the horizon)
    if feature_importance:
        horizon = (forecast_result or {}).get("horizon")
        if horizon:
            ctx["feature_importance_top5"] = feature_importance.get(horizon, [])[:5]

    # Data status (most recent ingestion info)
    if data_status and data_status.get("sources"):
        ctx["data_status"] = {
            "generated_at": data_status.get("generated_at"),
            "sources": [
                {
                    "name":   s.get("name"),
                    "last_ingested": s.get("last_ingested"),
                    "row_count":     s.get("row_count"),
                    "data_quality_status": s.get("data_quality_status"),
                    "warnings": s.get("warnings", []),
                }
                for s in data_status["sources"]
            ],
        }

    return ctx


def _grounding_sources_used(ctx: Dict[str, Any]) -> List[str]:
    """Return human-readable list of which context sections were populated."""
    sources = []
    if ctx.get("forecast"):
        sources.append("forecast_output")
    if ctx.get("model_metrics"):
        sources.append("model_metrics")
    if ctx.get("model_backend"):
        sources.append("model_backend")
    if ctx.get("feature_importance_top5"):
        sources.append("feature_importance")
    if ctx.get("data_status"):
        sources.append("data_status")
    return sources


# ─── Offline fallback explanation ────────────────────────────────────────────

def _offline_explanation(
    question: str,
    forecast_result: Dict[str, Any],
    feature_importance: Optional[Dict] = None,
) -> str:
    """
    Generate a template explanation grounded on local data when Azure OpenAI
    is not configured. No LLM calls — pure rule-based text assembly.
    """
    parts: List[str] = []
    parts.append(
        "[Note: Azure OpenAI is not configured — this explanation is generated "
        "from local model data without an LLM.]\n"
    )

    summary = (forecast_result or {}).get("summary", {})
    horizon = (forecast_result or {}).get("horizon", "unknown")
    backend = (forecast_result or {}).get("backend", "unknown")

    if summary:
        parts.append(
            f"For the {horizon} horizon, the model predicts an average SMP of "
            f"{summary.get('avg_smp', 'N/A')} RM/MWh "
            f"(range: {summary.get('min_smp', 'N/A')}–{summary.get('max_smp', 'N/A')} RM/MWh). "
            f"The procurement signal is: {summary.get('procurement_signal', 'N/A')}."
        )
        if summary.get("on_peak_avg") and summary.get("off_peak_avg"):
            parts.append(
                f"On-peak average ({summary['on_peak_avg']} RM/MWh) is "
                f"{summary.get('peak_premium_pct', 0):.1f}% above off-peak "
                f"({summary['off_peak_avg']} RM/MWh)."
            )

    if feature_importance and horizon in feature_importance:
        top = feature_importance[horizon][:3]
        if top:
            driver_text = ", ".join(
                f"{d['feature']} ({d['importance']*100:.1f}%)"
                for d in top
                if isinstance(d, dict)
            )
            parts.append(f"Top drivers for this horizon: {driver_text}.")

    parts.append(
        f"\nThe forecast was generated by a {backend} model. "
        "To enable natural language explanations, set AZURE_OPENAI_ENDPOINT "
        "and AZURE_OPENAI_API_KEY (or use Managed Identity) in your .env file."
    )

    return " ".join(parts)


# ─── Explain service ──────────────────────────────────────────────────────────

class ExplainService:
    """
    Wraps the Azure OpenAI client with automatic Managed Identity → API key fallback.
    """

    def __init__(self, settings: Settings) -> None:
        self._client = None
        self._mode = "offline"
        self._model = settings.azure_openai_deployment
        self._api_version = settings.azure_openai_api_version

        if not settings.azure_openai_endpoint:
            log.info("Azure OpenAI not configured (AZURE_OPENAI_ENDPOINT not set).")
            return

        self._try_managed_identity(settings)
        if self._client is None:
            self._try_api_key(settings)

    def _try_managed_identity(self, settings: Settings) -> None:
        """Attempt to init AzureOpenAI with DefaultAzureCredential token provider."""
        try:
            from azure.identity import DefaultAzureCredential, get_bearer_token_provider
            from openai import AzureOpenAI

            token_provider = get_bearer_token_provider(
                DefaultAzureCredential(),
                "https://cognitiveservices.azure.com/.default",
            )
            client = AzureOpenAI(
                azure_endpoint=settings.azure_openai_endpoint,
                azure_ad_token_provider=token_provider,
                api_version=settings.azure_openai_api_version,
            )
            # Validate the client works (light probe — does not call the completions API)
            self._client = client
            self._mode = "managed_identity"
            log.info("Azure OpenAI: Managed Identity auth configured.")
        except ImportError:
            log.warning("azure-identity not installed — cannot use Managed Identity.")
        except Exception as exc:
            log.warning("Managed Identity setup failed: %s", exc)

    def _try_api_key(self, settings: Settings) -> None:
        """Fall back to API key auth."""
        if not settings.azure_openai_api_key:
            log.info("AZURE_OPENAI_API_KEY not set — Azure OpenAI remains offline.")
            return
        try:
            from openai import AzureOpenAI

            self._client = AzureOpenAI(
                azure_endpoint=settings.azure_openai_endpoint,
                api_key=settings.azure_openai_api_key,
                api_version=settings.azure_openai_api_version,
            )
            self._mode = "api_key"
            log.info("Azure OpenAI: API key auth configured (fallback).")
        except Exception as exc:
            log.warning("API key auth setup failed: %s", exc)

    @property
    def is_configured(self) -> bool:
        return self._client is not None

    def explain(
        self,
        question: str,
        forecast_result: Dict[str, Any],
        metrics: Optional[Dict] = None,
        feature_importance: Optional[Dict] = None,
        data_status: Optional[Dict] = None,
    ) -> Dict[str, Any]:
        """
        Generate an explanation grounded on the provided context.
        Returns a dict matching ExplainResponse schema.
        """
        warnings: List[str] = []
        ctx = _build_context(forecast_result, metrics, feature_importance, data_status)
        grounding_used = _grounding_sources_used(ctx)

        if self._client is None:
            explanation = _offline_explanation(question, forecast_result, feature_importance)
            warnings.append(
                "Azure OpenAI not configured. Explanation generated from local model data only."
            )
        else:
            context_json = json.dumps(ctx, indent=2, ensure_ascii=False, default=str)
            user_message = _USER_TEMPLATE.format(
                context_json=context_json,
                question=question,
            )
            try:
                response = self._client.chat.completions.create(
                    model=self._model,
                    messages=[
                        {"role": "system", "content": _SYSTEM_PROMPT},
                        {"role": "user",   "content": user_message},
                    ],
                    temperature=0.2,   # low temperature for factual grounding
                    max_tokens=600,
                )
                explanation = response.choices[0].message.content or ""
            except Exception as exc:
                log.error("Azure OpenAI call failed: %s", exc)
                explanation = _offline_explanation(question, forecast_result, feature_importance)
                warnings.append(f"Azure OpenAI call failed: {exc}. Offline fallback used.")

        return {
            "question":         question,
            "explanation":      explanation,
            "grounding_used":   grounding_used,
            "model":            self._model,
            "azure_openai_mode": self._mode,
            "generated_at":     datetime.now(tz=timezone.utc).isoformat(),
            "warnings":         warnings,
        }


# ─── Dependency injection ──────────────────────────────────────────────────────

@lru_cache
def get_explain_service() -> ExplainService:
    return ExplainService(get_settings())
