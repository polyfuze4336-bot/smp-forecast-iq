# â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
# services/data_service.py â€” Data pipeline status service
#
# Reads data/data_status.json (written by ml/ingest_public_data.py) and
# returns a structured DataStatusResponse. Falls back to a synthetic response
# if the file is not found.
# â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

from config import get_settings

log = logging.getLogger(__name__)


class DataService:
    """Returns data pipeline status from the canonical data_status.json file."""

    def __init__(self, data_status_path: Path, artifacts_dir: Path) -> None:
        self._status_path   = data_status_path
        self._artifacts_dir = artifacts_dir

    def get_status(self) -> Dict[str, Any]:
        """
        Read data/data_status.json and return as a dict matching DataStatusResponse.
        Enriches the response with training dataset info from ml/artifacts/ if available.
        Falls back to synthetic status if the file is missing.
        """
        raw: Dict[str, Any] = {}

        if self._status_path.exists():
            try:
                raw = json.loads(self._status_path.read_text(encoding="utf-8"))
            except Exception as exc:
                log.warning("Could not read data_status.json: %s", exc)

        if not raw:
            log.warning("data_status.json not found at %s â€” returning synthetic status.", self._status_path)
            raw = self._synthetic_status()

        # Enrich with training dataset info
        raw["training_dataset"] = self._training_dataset_info()
        raw["demo_mode"]        = True  # always true until live ingestion is wired up

        return raw

    # â”€â”€â”€ Training dataset info â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

    def _training_dataset_info(self) -> Optional[Dict]:
        """Return summary info about the curated training dataset if it exists."""
        parquet_path = self._artifacts_dir.parent.parent / "data" / "curated" / "smp_training_dataset.parquet"
        fi_path      = self._artifacts_dir / "feature_importance.json"
        metrics_path = self._artifacts_dir / "metrics.json"

        info: Dict[str, Any] = {}

        if parquet_path.exists():
            info["path"]    = str(parquet_path.relative_to(parquet_path.parent.parent.parent))
            info["exists"]  = True
            try:
                import pandas as pd
                df = pd.read_parquet(parquet_path, columns=["timestamp"])
                info["row_count"]  = len(df)
                info["date_start"] = str(df["timestamp"].min())
                info["date_end"]   = str(df["timestamp"].max())
            except Exception as exc:
                log.debug("Could not read parquet metadata: %s", exc)
        else:
            info["exists"] = False
            info["hint"]   = "Run ml/feature_engineering.py to generate the training dataset."

        info["models_trained"]   = [
            h for h in ("1d", "7d", "30d", "90d")
            if (self._artifacts_dir / f"model_{h}.joblib").exists()
        ]
        info["metrics_available"] = metrics_path.exists()

        return info

    # â”€â”€â”€ Synthetic fallback â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

    def _synthetic_status(self) -> Dict:
        now = datetime.now(tz=timezone.utc)
        return {
            "generated_at": now.isoformat(),
            "date_range": {
                "start": (now - timedelta(days=7)).strftime("%Y-%m-%d"),
                "end":    now.strftime("%Y-%m-%d"),
            },
            "sources": [
                {
                    "source": "smp",
                    "name":   "Single Buyer SMP (Synthetic)",
                    "url":    "https://singlebuyer.com.my/market/market-data/system-marginal-price",
                    "last_ingested": (now - timedelta(minutes=30)).isoformat(),
                    "row_count": 336,
                    "ingestion_mode": "C",
                    "mode_description": "Synthetic realistic data (demo / offline fallback)",
                    "data_quality_status": "ok",
                    "warnings": ["Synthetic data â€” run ml/ingest_public_data.py for live data"],
                    "error": None,
                },
                {
                    "source": "demand",
                    "name":   "Single Buyer Demand (Synthetic)",
                    "url":    "https://singlebuyer.com.my/market/market-data/demand",
                    "last_ingested": (now - timedelta(minutes=30)).isoformat(),
                    "row_count": 336,
                    "ingestion_mode": "C",
                    "mode_description": "Synthetic realistic data (demo / offline fallback)",
                    "data_quality_status": "ok",
                    "warnings": ["Synthetic data â€” run ml/ingest_public_data.py for live data"],
                    "error": None,
                },
                {
                    "source": "gso",
                    "name":   "GSO System Generation Profile (Synthetic)",
                    "url":    "https://www.gso.org.my/SystemData/CurrentGen.aspx",
                    "last_ingested": (now - timedelta(hours=1)).isoformat(),
                    "row_count": 1008,
                    "ingestion_mode": "C",
                    "mode_description": "Synthetic realistic data (demo / offline fallback)",
                    "data_quality_status": "ok",
                    "warnings": ["Synthetic data â€” run ml/ingest_public_data.py for live data"],
                    "error": None,
                },
                {
                    "source": "fuel_prices",
                    "name":   "Fuel Price Indices (Synthetic)",
                    "url":    None,
                    "last_ingested": (now - timedelta(days=1)).isoformat(),
                    "row_count": 29,
                    "ingestion_mode": "C",
                    "mode_description": "Synthetic realistic data (demo / offline fallback)",
                    "data_quality_status": "ok",
                    "warnings": ["Synthetic data â€” run ml/ingest_public_data.py for live data"],
                    "error": None,
                },
            ],
        }


# â”€â”€â”€ Dependency injection â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

@lru_cache
def get_data_service() -> DataService:
    settings = get_settings()
    return DataService(
        data_status_path=settings.get_data_status_path(),
        artifacts_dir=settings.get_artifacts_dir(),
    )
