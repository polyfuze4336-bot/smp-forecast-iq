# ─────────────────────────────────────────────────────────────────────────────
# routers/data.py — GET /data/status
# ─────────────────────────────────────────────────────────────────────────────

from fastapi import APIRouter, Depends

from models.schemas import DataStatusResponse
from services.data_service import DataService, get_data_service

router = APIRouter()


@router.get("/status", response_model=DataStatusResponse, summary="Data pipeline status")
async def get_data_status(
    service: DataService = Depends(get_data_service),
) -> DataStatusResponse:
    """
    Return status of all data sources from `data/data_status.json`.

    The file is written by `ml/ingest_public_data.py` after each ingestion run.
    It includes per-source metadata:
    - Single Buyer SMP price feed
    - Single Buyer Demand feed
    - GSO System Generation Profile
    - Fuel price indices

    Also enriched with training dataset info (`data/curated/smp_training_dataset.parquet`).
    """
    return DataStatusResponse(**service.get_status())
