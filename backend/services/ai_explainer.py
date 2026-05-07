# ─────────────────────────────────────────────────────────────────────────────
# services/ai_explainer.py — Energy-market-analyst AI explainer
#
# Five explanation types, each with its own system + user prompt:
#   1. executive_summary   — 3-sentence C-suite briefing
#   2. forecast_drivers    — what's driving the SMP forecast (demand, fuel, etc.)
#   3. scenario_impact     — how a what-if scenario shifts prices and why
#   4. risk_uncertainty    — confidence level, data quality, model limitations
#   5. next_action         — concrete procurement recommendation
#
# Auth priority (same as explain_service.py):
#   Managed Identity  →  API key  →  offline rule-based fallback
#
# Grounding contract (strictly enforced via system prompt):
#   - LLM may only cite facts from the [CONTEXT] block.
#   - Missing values must be acknowledged, not invented.
#   - Confidence level is derived from data_quality_status of each source.
# ─────────────────────────────────────────────────────────────────────────────

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any, Dict, List, Literal, Optional

from config import Settings, get_settings

log = logging.getLogger(__name__)

# ─────────────────────────────────────────────────────────────────────────────
# Type alias
# ─────────────────────────────────────────────────────────────────────────────

ExplainType = Literal[
    "executive_summary",
    "forecast_drivers",
    "scenario_impact",
    "risk_uncertainty",
    "next_action",
]

# ─────────────────────────────────────────────────────────────────────────────
# Shared system prompt  (injected for every request)
# ─────────────────────────────────────────────────────────────────────────────

_BASE_SYSTEM = """\
You are a senior energy market analyst specialising in Malaysia's National Energy Market (NEM).
Your audience is an SMB electricity buyer — they understand business costs but not power-system \
engineering.

ALWAYS-TRUE Malaysia NEM facts (do not cite these as coming from the context):
• SMP (System Marginal Price) is denominated in RM/MWh.
• Normal range 100–400 RM/MWh; scarcity events reach 1,800 RM/MWh.
• Peak hours: 08:00–22:00 MYT on weekdays (excluding public holidays).
• Primary fuel mix: natural gas ~42 %, coal ~38 %, hydro ~15 %, renewables ~5 %.
• Key SMP drivers: gas/coal/oil price indices, demand-supply gap, reserve margin, \
generation mix, time-of-day, day-of-week seasonality.

GROUNDING RULES — mandatory, non-negotiable:
1. Use ONLY facts explicitly present in the [CONTEXT] block below.
2. When a value is missing from context, write: "Insufficient data for this assessment."
3. Never fabricate prices, percentages, dates, or market events not in [CONTEXT].
4. Cite specific numbers from [CONTEXT] wherever available \
(e.g., "gas_price_index carries 11.2 % feature importance for the 1d horizon").
5. State your CONFIDENCE level: HIGH / MEDIUM / LOW, and justify it in one sentence \
referencing data_quality_status and any synthetic-data warnings.
6. If asked something outside energy markets or the provided forecast, politely redirect.
7. Be concise. Avoid hedge-phrases like "it seems" or "perhaps". Use direct, professional \
language.
"""

# ─────────────────────────────────────────────────────────────────────────────
# Per-explanation-type user prompts
# ─────────────────────────────────────────────────────────────────────────────

_PROMPTS: Dict[ExplainType, str] = {

    "executive_summary": """\
[CONTEXT]
{context_json}

Write a 3–4 sentence executive summary for the above SMP forecast.
Structure:
1. What is the expected SMP level and direction over the forecast horizon?
2. What are the two or three main drivers (name them and cite their feature importance \
if available)?
3. What is the CONFIDENCE level (HIGH/MEDIUM/LOW) and why?
4. One-line bottom-line: what does this mean for the buyer's electricity bill?

Keep language non-technical. Do not use jargon. Maximum 120 words.""",

    "forecast_drivers": """\
[CONTEXT]
{context_json}

Explain in detail what is driving the SMP forecast for the stated horizon.
Cover each of the following if data is available in [CONTEXT]:
• Demand outlook (demand_mw, demand growth)
• Reserve margin / available generation capacity
• Fuel cost signals (gas_price_index, coal_price_index, oil_price_index)
• Generation mix (renewable share, hydro, gas, coal)
• Time-of-day and day-of-week patterns (peak/off-peak premium)
• Recent historical SMP trend (smp_lag_1 if provided)
• Top feature importances from the ML model

For each driver: state the value from [CONTEXT], direction (bullish/bearish for SMP), \
and estimated magnitude if the model provides feature importance.

End with a one-sentence CONFIDENCE assessment.""",

    "scenario_impact": """\
[CONTEXT]
{context_json}

This context contains a base forecast and a scenario forecast with adjustments applied.
Explain:
1. What assumptions were changed in the scenario (list each adjustment and its magnitude)?
2. How much did average SMP change in absolute (RM/MWh) and percentage terms?
3. Which driver(s) account for most of the change, and why?
4. How many forecast periods saw higher prices vs. lower prices vs. the base?
5. What does this imply for procurement strategy — should the buyer act before \
or after the scenario risk materialises?

Be quantitative. Reference the delta values from [CONTEXT].
End with CONFIDENCE: HIGH/MEDIUM/LOW and one-sentence justification.""",

    "risk_uncertainty": """\
[CONTEXT]
{context_json}

Provide a risk and uncertainty assessment for this SMP forecast.
Address:
1. Model confidence interval: what is the CI width (ci_pct, upper–lower spread)?  \
   Is the spread narrow (tight forecast) or wide (high uncertainty)?
2. Data quality: for each data source in data_status, report its \
   data_quality_status and any warnings (e.g., synthetic data in use).
3. Model performance: state MAE, MAPE, R² and directional accuracy from model_metrics; \
   interpret what these mean for a buyer making a procurement decision.
4. Known limitations: longer horizons (30d/90d) typically have lower R² — explain \
   why and how the buyer should adjust reliance on the forecast.
5. External risks not captured by the model: regulatory changes, forced outages, \
   extreme weather events.

Rate overall CONFIDENCE: HIGH / MEDIUM / LOW with a two-sentence justification.""",

    "next_action": """\
[CONTEXT]
{context_json}

Based solely on the forecast data in [CONTEXT], recommend a specific procurement action.
Follow this structure:
1. SIGNAL: state the procurement_signal from the forecast summary \
   (SPOT_FAVORABLE / BUY_NOW / HEDGE_50 / WAIT) and explain its meaning.
2. RATIONALE: in 2–3 sentences, justify the recommendation using SMP level, \
   trend, and key driver data from [CONTEXT].
3. TIMING: when should the buyer act? Reference the forecast horizon and \
   peak_timestamp if available.
4. HEDGE SUGGESTION: if SMP is volatile (wide CI or MAPE > 10%), suggest \
   a split strategy (e.g., "lock in 50 % now, keep 50 % spot").
5. CAVEAT: one sentence on the main data limitation affecting this recommendation.

Keep the action concrete. Avoid vague advice like "monitor the situation". \
Maximum 150 words.""",
}

# ─────────────────────────────────────────────────────────────────────────────
# Context assembly
# ─────────────────────────────────────────────────────────────────────────────

def _confidence_level(data_status: Optional[Dict]) -> str:
    """
    Derive HIGH / MEDIUM / LOW from data_quality_status of all sources.
    - HIGH   → all sources are 'live' or 'ok'
    - MEDIUM → at least one source is synthetic or has warnings
    - LOW    → at least one source has status 'error' or 'stale'
    """
    if not data_status or not data_status.get("sources"):
        return "LOW"
    statuses = [s.get("data_quality_status", "unknown") for s in data_status["sources"]]
    warnings = any(s.get("warnings") for s in data_status["sources"])
    ingestion_modes = [s.get("ingestion_mode", "") for s in data_status["sources"]]
    has_error_or_stale = any(st in ("error", "stale") for st in statuses)
    has_synthetic = any(m == "C" for m in ingestion_modes)  # "C" = synthetic/cached
    if has_error_or_stale:
        return "LOW"
    if has_synthetic or warnings:
        return "MEDIUM"
    return "HIGH"


def _build_context(
    forecast_result: Optional[Dict[str, Any]] = None,
    scenario_result: Optional[Dict[str, Any]] = None,
    metrics: Optional[Dict] = None,
    feature_importance: Optional[Dict] = None,
    data_status: Optional[Dict] = None,
    market_inputs: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Assemble the grounding context that is passed verbatim to the LLM.
    Only populates keys whose source data is present — nothing is fabricated.
    """
    ctx: Dict[str, Any] = {}

    # ── Forecast output ──────────────────────────────────────────────────────
    if forecast_result:
        summary = forecast_result.get("summary", {})
        ctx["forecast"] = {
            "horizon":             forecast_result.get("horizon"),
            "model_used":          forecast_result.get("model_used"),
            "backend":             forecast_result.get("backend"),
            "display_periods":     forecast_result.get("display_periods"),
            "display_resolution":  forecast_result.get("display_resolution"),
            "ci_pct":              forecast_result.get("ci_pct"),
            "generated_at":        forecast_result.get("generated_at"),
            "warnings":            forecast_result.get("warnings") or [],
        }
        if summary:
            ctx["forecast"]["summary"] = {
                "avg_smp":             summary.get("avg_smp"),
                "min_smp":             summary.get("min_smp"),
                "max_smp":             summary.get("max_smp"),
                "peak_timestamp":      summary.get("peak_timestamp"),
                "on_peak_avg":         summary.get("on_peak_avg"),
                "off_peak_avg":        summary.get("off_peak_avg"),
                "peak_premium_pct":    summary.get("peak_premium_pct"),
                "procurement_signal":  summary.get("procurement_signal"),
            }
        if forecast_result.get("top_drivers"):
            ctx["forecast"]["top_drivers"] = forecast_result["top_drivers"][:5]

    # ── Scenario comparison (for scenario_impact) ────────────────────────────
    if scenario_result:
        ctx["scenario"] = {
            "label":             scenario_result.get("scenario_label"),
            "adjustments_applied": scenario_result.get("adjustments_applied", {}),
            "base_avg_smp":      (scenario_result.get("base", {}) or {}).get("summary", {}).get("avg_smp"),
            "scenario_avg_smp":  (scenario_result.get("scenario", {}) or {}).get("summary", {}).get("avg_smp"),
            "delta": {
                "avg_smp_delta":      scenario_result.get("delta", {}).get("avg_smp_delta"),
                "avg_smp_delta_pct":  scenario_result.get("delta", {}).get("avg_smp_delta_pct"),
                "max_smp_delta":      scenario_result.get("delta", {}).get("max_smp_delta"),
                "periods_higher":     scenario_result.get("delta", {}).get("periods_higher"),
                "periods_lower":      scenario_result.get("delta", {}).get("periods_lower"),
            },
        }

    # ── Market inputs used for this forecast ─────────────────────────────────
    if market_inputs:
        ctx["market_inputs"] = {
            k: v for k, v in market_inputs.items()
            if k in (
                "demand_mw", "available_capacity_mw",
                "gas_price_index", "coal_price_index", "oil_price_index",
                "smp_lag_1", "demand_growth_pct", "gas_price_change_pct",
                "coal_price_change_pct", "available_generation_change_pct",
                "renewable_mix_change_pct",
            )
        }

    # ── Model performance metrics ─────────────────────────────────────────────
    if metrics:
        horizon = (forecast_result or {}).get("horizon") or (scenario_result or {}).get("horizon")
        horizons_data = metrics.get("horizons", metrics)
        if horizon and isinstance(horizons_data, dict) and horizon in horizons_data:
            h_data = horizons_data[horizon]
            for split in ("test", "val", "train"):
                m = h_data.get(split, {}) if isinstance(h_data, dict) else {}
                if m:
                    ctx["model_performance"] = {
                        "horizon":  horizon,
                        "split":    split,
                        "mae_rm_per_mwh":        m.get("mae"),
                        "rmse_rm_per_mwh":       m.get("rmse"),
                        "mape_pct":              m.get("mape"),
                        "r2":                    m.get("r2"),
                        "directional_accuracy":  m.get("directional_accuracy"),
                        "n_samples":             h_data.get("split", {}).get(f"{split}_rows"),
                    }
                    break

    # ── Feature importance (top-5 for the horizon) ───────────────────────────
    if feature_importance:
        horizon = (forecast_result or {}).get("horizon") or (scenario_result or {}).get("horizon")
        if horizon:
            top = (feature_importance.get(horizon) or [])[:5]
            if top:
                ctx["feature_importance_top5"] = [
                    {"feature": d.get("feature"), "importance_pct": round(d.get("importance", 0) * 100, 2)}
                    for d in top
                ]

    # ── Data source quality (feeds confidence rating) ────────────────────────
    if data_status and data_status.get("sources"):
        ctx["data_quality"] = {
            "overall_confidence": _confidence_level(data_status),
            "generated_at":       data_status.get("generated_at"),
            "sources": [
                {
                    "name":                s.get("name"),
                    "ingestion_mode":      s.get("ingestion_mode"),
                    "mode_description":    s.get("mode_description"),
                    "data_quality_status": s.get("data_quality_status"),
                    "last_ingested":       s.get("last_ingested"),
                    "row_count":           s.get("row_count"),
                    "warnings":            s.get("warnings", []),
                }
                for s in data_status["sources"]
            ],
        }

    return ctx


def _grounding_sources(ctx: Dict[str, Any]) -> List[str]:
    mapping = [
        ("forecast",              "forecast_output"),
        ("scenario",              "scenario_comparison"),
        ("market_inputs",         "market_inputs"),
        ("model_performance",     "model_metrics"),
        ("feature_importance_top5", "feature_importance"),
        ("data_quality",          "data_quality"),
    ]
    return [label for key, label in mapping if ctx.get(key)]


# ─────────────────────────────────────────────────────────────────────────────
# Offline fallback generators  (one per explanation type)
# ─────────────────────────────────────────────────────────────────────────────

def _offline(
    explain_type: ExplainType,
    ctx: Dict[str, Any],
    feature_importance: Optional[Dict] = None,
) -> str:
    """Rule-based explanations when Azure OpenAI is unavailable."""
    note = (
        "[Offline mode — Azure OpenAI is not configured. "
        "This explanation is generated from local model data without an LLM.]\n\n"
    )

    forecast = ctx.get("forecast", {})
    summary  = forecast.get("summary", {})
    scenario = ctx.get("scenario", {})
    perf     = ctx.get("model_performance", {})
    dq       = ctx.get("data_quality", {})
    horizon  = forecast.get("horizon", "unknown")
    avg_smp  = summary.get("avg_smp")
    signal   = summary.get("procurement_signal", "N/A")
    confidence = dq.get("overall_confidence", "MEDIUM")

    top_drivers: List[str] = []
    for d in ctx.get("feature_importance_top5", []):
        top_drivers.append(f"{d['feature']} ({d['importance_pct']} %)")

    if explain_type == "executive_summary":
        avg_str = f"{avg_smp:.2f} RM/MWh" if avg_smp is not None else "N/A"
        drivers_str = ", ".join(top_drivers[:3]) if top_drivers else "time-of-day patterns and fuel costs"
        return (
            f"{note}"
            f"For the {horizon} horizon, forecast average SMP is {avg_str}. "
            f"Key drivers include {drivers_str}. "
            f"Procurement signal: {signal}. "
            f"Overall data confidence: {confidence} — "
            + ("some sources are using synthetic data." if confidence != "HIGH" else "all sources are live.")
        )

    if explain_type == "forecast_drivers":
        mi = ctx.get("market_inputs", {})
        lines = [note, f"Horizon: {horizon}. Average forecast SMP: {avg_smp} RM/MWh.\n"]
        if mi.get("demand_mw"):
            lines.append(f"• Demand: {mi['demand_mw']} MW")
        if mi.get("available_capacity_mw"):
            lines.append(f"• Available capacity: {mi['available_capacity_mw']} MW")
        if mi.get("gas_price_index"):
            lines.append(f"• Gas price index: {mi['gas_price_index']}")
        if mi.get("coal_price_index"):
            lines.append(f"• Coal price index: {mi['coal_price_index']}")
        if top_drivers:
            lines.append(f"\nTop ML feature importances: {', '.join(top_drivers[:5])}")
        lines.append(f"\nConfidence: {confidence}")
        return "\n".join(lines)

    if explain_type == "scenario_impact":
        delta = scenario.get("delta", {})
        adj   = scenario.get("adjustments_applied", {})
        lines = [note]
        if adj:
            lines.append(f"Adjustments applied: {json.dumps(adj)}")
        if delta.get("avg_smp_delta") is not None:
            sign = "+" if delta["avg_smp_delta"] >= 0 else ""
            lines.append(
                f"Average SMP change: {sign}{delta['avg_smp_delta']:.2f} RM/MWh "
                f"({sign}{delta.get('avg_smp_delta_pct', 0):.1f} %)"
            )
            lines.append(
                f"Periods with higher SMP: {delta.get('periods_higher', 'N/A')} | "
                f"lower: {delta.get('periods_lower', 'N/A')}"
            )
        lines.append(f"\nConfidence: {confidence}")
        return "\n".join(lines)

    if explain_type == "risk_uncertainty":
        lines = [note]
        if perf:
            lines.append(
                f"Model performance ({horizon} test set): "
                f"MAE={perf.get('mae_rm_per_mwh')} RM/MWh, "
                f"MAPE={perf.get('mape_pct')} %, "
                f"R²={perf.get('r2')}, "
                f"Directional accuracy={perf.get('directional_accuracy')}"
            )
        synth_sources = [
            s["name"] for s in dq.get("sources", [])
            if s.get("ingestion_mode") == "C"
        ]
        if synth_sources:
            lines.append(f"Synthetic data in use for: {', '.join(synth_sources)}")
        lines.append(f"\nOverall confidence: {confidence}")
        return "\n".join(lines)

    if explain_type == "next_action":
        avg_str = f"{avg_smp:.2f} RM/MWh" if avg_smp is not None else "N/A"
        synth_warning = ""
        synth_sources = [
            s["name"] for s in dq.get("sources", [])
            if s.get("ingestion_mode") == "C"
        ]
        if synth_sources:
            synth_warning = f" Note: {', '.join(synth_sources)} are using synthetic data."
        return (
            f"{note}"
            f"Signal: {signal}.\n"
            f"Average forecast SMP is {avg_str} for the {horizon} horizon.\n"
            f"Consider acting according to the {signal} recommendation.{synth_warning}\n"
            f"Confidence: {confidence}."
        )

    # Fallback for unknown type
    return f"{note}Explanation type '{explain_type}' is not available in offline mode."


# ─────────────────────────────────────────────────────────────────────────────
# AIExplainer service class
# ─────────────────────────────────────────────────────────────────────────────

class AIExplainer:
    """
    Energy-market-analyst AI explainer backed by Azure OpenAI.

    Produces five structured explanation types from forecast / scenario data.
    Falls back to rule-based offline text when Azure OpenAI is unavailable.
    """

    # Token budgets per explanation type (balances depth vs. cost)
    _MAX_TOKENS: Dict[ExplainType, int] = {
        "executive_summary":  200,
        "forecast_drivers":   500,
        "scenario_impact":    400,
        "risk_uncertainty":   450,
        "next_action":        250,
    }

    def __init__(self, settings: Settings) -> None:
        self._client   = None
        self._mode     = "offline"
        self._model    = settings.azure_openai_deployment
        self._endpoint = settings.azure_openai_endpoint

        if not settings.azure_openai_endpoint:
            log.info("[AIExplainer] AZURE_OPENAI_ENDPOINT not set — offline mode.")
            return

        self._try_managed_identity(settings)
        if self._client is None:
            self._try_api_key(settings)

    # ── Auth helpers ──────────────────────────────────────────────────────────

    def _try_managed_identity(self, settings: Settings) -> None:
        try:
            from azure.identity import DefaultAzureCredential, get_bearer_token_provider
            from openai import AzureOpenAI

            token_provider = get_bearer_token_provider(
                DefaultAzureCredential(),
                "https://cognitiveservices.azure.com/.default",
            )
            self._client = AzureOpenAI(
                azure_endpoint=settings.azure_openai_endpoint,
                azure_ad_token_provider=token_provider,
                api_version=settings.azure_openai_api_version,
            )
            self._mode = "managed_identity"
            log.info("[AIExplainer] Managed Identity auth configured.")
        except ImportError:
            log.warning("[AIExplainer] azure-identity not installed.")
        except Exception as exc:
            log.warning("[AIExplainer] Managed Identity setup failed: %s", exc)

    def _try_api_key(self, settings: Settings) -> None:
        if not settings.azure_openai_api_key:
            log.info("[AIExplainer] No API key — remaining offline.")
            return
        try:
            from openai import AzureOpenAI

            self._client = AzureOpenAI(
                azure_endpoint=settings.azure_openai_endpoint,
                api_key=settings.azure_openai_api_key,
                api_version=settings.azure_openai_api_version,
            )
            self._mode = "api_key"
            log.info("[AIExplainer] API key auth configured.")
        except Exception as exc:
            log.warning("[AIExplainer] API key setup failed: %s", exc)

    @property
    def is_configured(self) -> bool:
        return self._client is not None

    @property
    def mode(self) -> str:
        return self._mode

    # ── Core explain method ───────────────────────────────────────────────────

    def explain(
        self,
        explain_type: ExplainType,
        forecast_result: Optional[Dict[str, Any]] = None,
        scenario_result: Optional[Dict[str, Any]] = None,
        metrics: Optional[Dict]      = None,
        feature_importance: Optional[Dict] = None,
        data_status: Optional[Dict]  = None,
        market_inputs: Optional[Dict[str, Any]] = None,
        extra_question: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Generate one of the five structured explanations.

        Parameters
        ----------
        explain_type       : one of the five ExplainType literals
        forecast_result    : ForecastResponse dict (serialised)
        scenario_result    : ScenarioResponse dict (for scenario_impact)
        metrics            : raw metrics.json dict from model_service
        feature_importance : raw feature_importance.json dict from model_service
        data_status        : DataStatusResponse dict from data_service
        market_inputs      : optional raw market input values used for the forecast
        extra_question     : optional free-text question appended to the prompt

        Returns
        -------
        dict matching AiExplainResponse schema
        """
        warnings_out: List[str] = []

        # Validate type
        valid_types = set(_PROMPTS.keys())
        if explain_type not in valid_types:
            return {
                "explain_type":      explain_type,
                "explanation":       f"Unknown explain_type '{explain_type}'. Valid: {sorted(valid_types)}.",
                "confidence":        "LOW",
                "grounding_used":    [],
                "azure_openai_mode": self._mode,
                "model":             self._model,
                "generated_at":      datetime.now(tz=timezone.utc).isoformat(),
                "warnings":          [f"Unknown explain_type: {explain_type}"],
            }

        ctx = _build_context(
            forecast_result=forecast_result,
            scenario_result=scenario_result,
            metrics=metrics,
            feature_importance=feature_importance,
            data_status=data_status,
            market_inputs=market_inputs,
        )
        grounding = _grounding_sources(ctx)
        confidence = ctx.get("data_quality", {}).get("overall_confidence", "MEDIUM")

        if self._client is None:
            explanation = _offline(explain_type, ctx, feature_importance)
            warnings_out.append(
                "Azure OpenAI not configured — rule-based offline explanation returned."
            )
        else:
            context_json = json.dumps(ctx, indent=2, ensure_ascii=False, default=str)
            user_prompt  = _PROMPTS[explain_type].format(context_json=context_json)
            if extra_question:
                user_prompt += f"\n\nAdditional question: {extra_question}"

            try:
                response = self._client.chat.completions.create(
                    model=self._model,
                    messages=[
                        {"role": "system", "content": _BASE_SYSTEM},
                        {"role": "user",   "content": user_prompt},
                    ],
                    temperature=0.15,   # near-deterministic for grounded analysis
                    max_tokens=self._MAX_TOKENS[explain_type],
                )
                explanation = (response.choices[0].message.content or "").strip()
                # Detect if the LLM itself flagged low data quality
                if "insufficient data" in explanation.lower():
                    warnings_out.append("LLM flagged missing context data in its response.")
            except Exception as exc:
                log.error("[AIExplainer] Azure OpenAI call failed (%s): %s", explain_type, exc)
                explanation = _offline(explain_type, ctx, feature_importance)
                warnings_out.append(f"Azure OpenAI call failed: {exc}. Offline fallback used.")

        return {
            "explain_type":      explain_type,
            "explanation":       explanation,
            "confidence":        confidence,
            "grounding_used":    grounding,
            "azure_openai_mode": self._mode,
            "model":             self._model,
            "generated_at":      datetime.now(tz=timezone.utc).isoformat(),
            "warnings":          warnings_out,
        }

    # ── Convenience: explain all five types at once ───────────────────────────

    def explain_full_briefing(
        self,
        forecast_result: Optional[Dict[str, Any]] = None,
        scenario_result: Optional[Dict[str, Any]] = None,
        metrics: Optional[Dict]      = None,
        feature_importance: Optional[Dict] = None,
        data_status: Optional[Dict]  = None,
        market_inputs: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Dict[str, Any]]:
        """
        Run all five explanation types and return as a keyed dict.

        Useful for a "full briefing" dashboard panel that shows all five
        sections without requiring five separate API calls.
        """
        results: Dict[str, Dict[str, Any]] = {}
        for etype in _PROMPTS.keys():
            results[etype] = self.explain(
                explain_type=etype,
                forecast_result=forecast_result,
                scenario_result=scenario_result,
                metrics=metrics,
                feature_importance=feature_importance,
                data_status=data_status,
                market_inputs=market_inputs,
            )
        return results


# ─────────────────────────────────────────────────────────────────────────────
# Dependency injection
# ─────────────────────────────────────────────────────────────────────────────

@lru_cache
def get_ai_explainer() -> AIExplainer:
    """Return a process-lifetime singleton (lru_cache, thread-safe for reads)."""
    return AIExplainer(get_settings())
