# ─────────────────────────────────────────────────────────────────────────────
# routers/explain.py — POST /explain
# ─────────────────────────────────────────────────────────────────────────────

from fastapi import APIRouter, Depends, HTTPException

from models.schemas import ExplainRequest, ExplainResponse
from services.data_service import DataService, get_data_service
from services.explain_service import ExplainService, get_explain_service
from services.model_service import ModelService, get_model_service

router = APIRouter()


@router.post("", response_model=ExplainResponse, summary="Explain a forecast with Azure OpenAI")
async def post_explain(
    request: ExplainRequest,
    explain_svc: ExplainService = Depends(get_explain_service),
    model_svc:   ModelService   = Depends(get_model_service),
    data_svc:    DataService    = Depends(get_data_service),
) -> ExplainResponse:
    """
    Generate a natural language explanation of a forecast result.

    The explanation is **strictly grounded** on:
    - The provided `forecast_result` (from POST /forecast)
    - Model evaluation metrics from `ml/artifacts/metrics.json`
    - Feature importances from `ml/artifacts/feature_importance.json`
    - Data pipeline status from `data/data_status.json`

    **Auth modes** (in priority order):
    1. Azure Managed Identity (`DefaultAzureCredential`)
    2. `AZURE_OPENAI_API_KEY` environment variable
    3. Offline fallback — rule-based explanation from local facts

    **Example request:**
    ```json
    {
      "forecast_result": { ...output from POST /forecast... },
      "question": "Why is SMP expected to be higher than usual this afternoon?"
    }
    ```
    """
    try:
        result = explain_svc.explain(
            question=request.question,
            forecast_result=request.forecast_result,
            metrics=model_svc.get_metrics(),
            feature_importance=model_svc.get_feature_importance(),
            data_status=data_svc.get_status(),
        )
        return ExplainResponse(**result)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Explanation failed: {exc}")
