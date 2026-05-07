# ─────────────────────────────────────────────────────────────────────────────
# routers/ai_explain.py — POST /ai-explain  and  POST /ai-explain/briefing
# ─────────────────────────────────────────────────────────────────────────────

from fastapi import APIRouter, Depends, HTTPException

from models.schemas import (
    AiExplainRequest,
    AiExplainResponse,
    AiFullBriefingResponse,
)
from services.ai_explainer import AIExplainer, get_ai_explainer
from services.model_service import ModelService, get_model_service
from services.data_service import DataService, get_data_service

router = APIRouter()


@router.post(
    "",
    response_model=AiExplainResponse,
    summary="Generate a structured AI explanation (one of five types)",
)
async def post_ai_explain(
    request: AiExplainRequest,
    explainer: AIExplainer = Depends(get_ai_explainer),
    model_svc: ModelService = Depends(get_model_service),
    data_svc:  DataService  = Depends(get_data_service),
) -> AiExplainResponse:
    """
    Generate one of five structured AI explanations backed by Azure OpenAI
    and grounded exclusively on the forecast / scenario data you provide.

    **Explanation types:**

    | `explain_type`       | Description |
    |----------------------|-------------|
    | `executive_summary`  | 3–4 sentence C-suite briefing on SMP outlook |
    | `forecast_drivers`   | Demand, fuel cost, reserve margin, generation mix analysis |
    | `scenario_impact`    | What changed, by how much, and why (requires `scenario_result`) |
    | `risk_uncertainty`   | CI width, data quality, model accuracy, external risks |
    | `next_action`        | Concrete procurement recommendation with hedge suggestion |

    **Grounding:** the LLM is instructed to use only facts from the payload.
    It will explicitly state "Insufficient data" rather than invent values.

    **Fallback:** if Azure OpenAI is not configured, returns a rule-based
    offline explanation clearly marked as such.
    """
    try:
        result = explainer.explain(
            explain_type=request.explain_type,
            forecast_result=request.forecast_result,
            scenario_result=request.scenario_result,
            metrics=model_svc.get_metrics(),
            feature_importance=model_svc.get_feature_importance(),
            data_status=data_svc.get_status(),
            market_inputs=request.market_inputs,
            extra_question=request.extra_question,
        )
        return AiExplainResponse(**result)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"AI explanation failed: {exc}")


@router.post(
    "/briefing",
    response_model=AiFullBriefingResponse,
    summary="Generate all five explanation types in a single request",
)
async def post_ai_briefing(
    request: AiExplainRequest,
    explainer: AIExplainer = Depends(get_ai_explainer),
    model_svc: ModelService = Depends(get_model_service),
    data_svc:  DataService  = Depends(get_data_service),
) -> AiFullBriefingResponse:
    """
    Runs all five explanation types in sequence and returns them as a
    single structured response.  Useful for a full-briefing dashboard panel.

    The `explain_type` field in the request body is ignored here — all five
    types are always generated.

    **Note:** this makes up to 5 Azure OpenAI calls (one per type).
    In offline mode all five are generated locally with no API calls.
    """
    try:
        metrics    = model_svc.get_metrics()
        fi         = model_svc.get_feature_importance()
        ds         = data_svc.get_status()

        all_results = explainer.explain_full_briefing(
            forecast_result=request.forecast_result,
            scenario_result=request.scenario_result,
            metrics=metrics,
            feature_importance=fi,
            data_status=ds,
            market_inputs=request.market_inputs,
        )
        return AiFullBriefingResponse(**{k: AiExplainResponse(**v) for k, v in all_results.items()})
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"AI briefing failed: {exc}")
