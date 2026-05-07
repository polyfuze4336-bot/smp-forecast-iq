"""
ingest_public_data.py — Ingest Malaysian energy market data (Peninsular Malaysia NEM)

Sources:
  1. SMP         — singlebuyer.com.my  (30-min half-hourly, actual & forecast, MYR/MWh)
  2. Demand      — singlebuyer.com.my  (30-min operational demand, MW)
  3. Supply      — singlebuyer.com.my  (day-ahead capacity mix by fuel type, MW)
  4. GSO         — gso.org.my          (10-min system generation profile, MW)
  5. Fuel prices — World Bank API / ST (natural gas MYR/MMBtu, coal USD/t, crude oil USD/bbl)

Ingestion Modes (tried in order for each source):
  A  Direct HTTP  — REST endpoints or ASP.NET WebForms HTML scraping
  B  Manual file  — CSV / XLSX from sample-data/ or --fuel-csv path
  C  Synthetic    — Realistic Malaysia-calibrated fallback; never blocks the pipeline

Output:
  data/raw/               Raw ingested files, one CSV per source per run
  data/curated/           Cleaned standardised data — CSV + Parquet
  data/data_status.json   Per-source ingestion metadata and quality report

Usage:
  python ml/ingest_public_data.py
  python ml/ingest_public_data.py --start 2026-04-01 --end 2026-05-07
  python ml/ingest_public_data.py --sources smp demand gso
  python ml/ingest_public_data.py --fuel-csv sample-data/fuel_prices.csv
  python ml/ingest_public_data.py --mode C          # force synthetic for all sources
  python ml/ingest_public_data.py --mode A          # direct HTTP only (no fallback)

TODO: Schedule via Azure Functions timer trigger or Azure Data Factory pipeline.
      See infra/main.bicep for the timer-triggered function stub.
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import sys
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import List, Optional, Tuple
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

try:
    from bs4 import BeautifulSoup
    _HAS_BS4 = True
except ImportError:
    _HAS_BS4 = False

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger(__name__)

# ─── Constants & Paths ────────────────────────────────────────────────────────

MYT = ZoneInfo("Asia/Kuala_Lumpur")

PROJECT_ROOT    = Path(__file__).parent.parent
DATA_RAW_DIR    = PROJECT_ROOT / "data" / "raw"
DATA_CURATED_DIR = PROJECT_ROOT / "data" / "curated"
DATA_STATUS_FILE = PROJECT_ROOT / "data" / "data_status.json"
SAMPLE_DATA_DIR  = PROJECT_ROOT / "sample-data"

ALL_SOURCES = ["smp", "demand", "supply", "gso", "fuel"]

SOURCE_META: dict = {
    "smp": {
        "name": "Single Buyer SMP",
        "url":  "https://singlebuyer.com.my/market/market-data/system-marginal-price",
        "description": "Half-hourly actual & forecast System Marginal Price (MYR/MWh)",
    },
    "demand": {
        "name": "Single Buyer Demand",
        "url":  "https://singlebuyer.com.my/market/market-data/demand",
        "description": "30-min operational demand forecast (MW)",
    },
    "supply": {
        "name": "Single Buyer Supply",
        "url":  "https://singlebuyer.com.my/market/market-data/supply",
        "description": "Day-ahead available capacity mix by fuel type (MW)",
    },
    "gso": {
        "name": "GSO System Generation Profile",
        "url":  "https://www.gso.org.my/SystemData/CurrentGen.aspx",
        "description": "10-min system generation profile (MW) — Grid System Operator",
    },
    "fuel": {
        "name": "Fuel / Generator Operating Costs",
        "url":  "https://api.worldbank.org/v2/en/indicator/PCOALAUUSDM",
        "description": "Natural gas (MYR/MMBtu), coal (USD/t), crude oil (USD/bbl)",
    },
}

# ─── Data classes ─────────────────────────────────────────────────────────────


@dataclass
class IngestionStatus:
    source: str
    name: str
    url: str
    last_ingested: str
    row_count: int
    ingestion_mode: str          # "A" | "B" | "C" | "N/A"
    mode_description: str
    data_quality_status: str     # "ok" | "warning" | "degraded"
    warnings: List[str] = field(default_factory=list)
    error: Optional[str] = None


# ─── HTTP helpers ──────────────────────────────────────────────────────────────

_BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)


def make_session(retries: int = 2, backoff: float = 0.5) -> requests.Session:
    session = requests.Session()
    retry = Retry(
        total=retries,
        backoff_factor=backoff,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET", "POST"],
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("https://", adapter)
    session.mount("http://",  adapter)
    session.headers.update({
        "User-Agent": _BROWSER_UA,
        "Accept": "application/json, text/html, */*",
        "Accept-Language": "en-US,en;q=0.9",
    })
    return session


def _safe_get(session: requests.Session, url: str, timeout: int = 15,
              **kwargs) -> Optional[requests.Response]:
    try:
        r = session.get(url, timeout=timeout, **kwargs)
        r.raise_for_status()
        return r
    except Exception as exc:
        log.debug("GET %s failed: %s", url, exc)
        return None


def _safe_post(session: requests.Session, url: str, timeout: int = 25,
               **kwargs) -> Optional[requests.Response]:
    try:
        r = session.post(url, timeout=timeout, **kwargs)
        r.raise_for_status()
        return r
    except Exception as exc:
        log.debug("POST %s failed: %s", url, exc)
        return None


# ─── Timestamp helpers ────────────────────────────────────────────────────────

def _make_30min_index(start: date, end: date) -> pd.DatetimeIndex:
    s = datetime(start.year, start.month, start.day, 0, 0)
    e = datetime(end.year,   end.month,   end.day,   23, 30)
    return pd.date_range(start=s, end=e, freq="30min", tz="Asia/Kuala_Lumpur")


def _make_10min_index(start: date, end: date) -> pd.DatetimeIndex:
    s = datetime(start.year, start.month, start.day, 0, 0)
    e = datetime(end.year,   end.month,   end.day,   23, 50)
    return pd.date_range(start=s, end=e, freq="10min", tz="Asia/Kuala_Lumpur")


def _ensure_myt(series: pd.Series) -> pd.Series:
    """Coerce a timestamp series to MYT-aware datetimes."""
    if pd.api.types.is_datetime64_any_dtype(series):
        if series.dt.tz is None:
            return series.dt.tz_localize("Asia/Kuala_Lumpur")
        return series.dt.tz_convert("Asia/Kuala_Lumpur")
    parsed = pd.to_datetime(series, errors="coerce")
    if parsed.dt.tz is None:
        parsed = parsed.dt.tz_localize("Asia/Kuala_Lumpur")
    return parsed


# ─── Synthetic data (Mode C) ──────────────────────────────────────────────────

# Malaysia Peninsular NEM — intraday shape for 48 half-hour periods
# Shaped after typical weekday demand profile (MYT)
_SMP_INTRADAY_48 = np.array([
    # 00:00-05:30  overnight low
    0.62, 0.60, 0.58, 0.57, 0.57, 0.57, 0.58, 0.59, 0.60, 0.62, 0.64, 0.67,
    # 06:00-09:30  morning ramp
    0.75, 0.83, 0.92, 1.00, 1.05, 1.08, 1.10, 1.12,
    # 10:00-11:30  mid-morning
    1.15, 1.18, 1.18, 1.17,
    # 12:00-13:30  lunch dip
    1.15, 1.12, 1.10, 1.12,
    # 14:00-17:30  afternoon peak
    1.20, 1.30, 1.38, 1.45, 1.48, 1.50, 1.48, 1.42,
    # 18:00-21:30  evening decline
    1.30, 1.22, 1.15, 1.08, 1.00, 0.93, 0.87, 0.82,
    # 22:00-23:30  late night
    0.78, 0.74, 0.70, 0.67,
])

_DEMAND_INTRADAY_48 = np.array([
    0.80, 0.79, 0.78, 0.77, 0.77, 0.77, 0.78, 0.79, 0.80, 0.81, 0.83, 0.86,
    0.92, 0.97, 1.02, 1.06, 1.09, 1.10, 1.12, 1.13,
    1.15, 1.16, 1.17, 1.17,
    1.15, 1.13, 1.11, 1.13,
    1.17, 1.22, 1.26, 1.28, 1.28, 1.27, 1.25, 1.22,
    1.18, 1.12, 1.06, 1.00, 0.96, 0.92, 0.88, 0.85,
    0.83, 0.82, 0.81, 0.80,
])

_MONTHLY_FACTOR = np.array([
    1.02, 1.03, 1.05, 1.05, 1.03, 1.00,   # Jan-Jun
    0.98, 0.98, 0.99, 1.01, 1.02, 1.04,   # Jul-Dec
])


def _synthetic_smp(start: date, end: date, seed: int = 42) -> pd.DataFrame:
    """
    Realistic synthetic SMP for Peninsular Malaysia NEM.
    Base: ~250 MYR/MWh | Peak: ~375 MYR/MWh | Off-peak: ~155 MYR/MWh
    Rare scarcity spikes to 1500 MYR/MWh (~0.3% of periods).
    """
    rng = np.random.default_rng(seed)
    idx = _make_30min_index(start, end)
    n   = len(idx)

    period = (idx.hour * 2 + idx.minute // 30).astype(int)  # 0-47
    seasonal  = _MONTHLY_FACTOR[idx.month - 1]
    weekend   = 1.0 - 0.12 * (idx.dayofweek >= 5).astype(float)
    noise     = rng.normal(1.0, 0.06, n)
    spike_f   = np.where(rng.random(n) < 0.003, rng.uniform(3.0, 6.0, n), 1.0)

    smp_act  = np.clip(250.0 * _SMP_INTRADAY_48[period] * seasonal * weekend * noise * spike_f, 50.0, 1800.0)
    smp_fc   = np.clip(smp_act * (1.0 + rng.normal(0, 0.04, n)), 50.0, 1800.0)

    return pd.DataFrame({
        "timestamp":           idx,
        "date":                idx.date,
        "period_no":           period + 1,
        "smp_actual_myr_mwh":  smp_act.round(2),
        "smp_forecast_myr_mwh": smp_fc.round(2),
        "ingestion_mode": "C",
        "source": "synthetic",
    })


def _synthetic_demand(start: date, end: date, seed: int = 42) -> pd.DataFrame:
    """Realistic synthetic demand for Peninsular Malaysia. Base: ~16 000 MW."""
    rng = np.random.default_rng(seed + 1)
    idx = _make_30min_index(start, end)
    n   = len(idx)

    period   = (idx.hour * 2 + idx.minute // 30).astype(int)
    seasonal = _MONTHLY_FACTOR[idx.month - 1]
    weekend  = 1.0 - 0.15 * (idx.dayofweek >= 5).astype(float)
    noise    = rng.normal(1.0, 0.02, n)

    act = np.clip(16_000.0 * _DEMAND_INTRADAY_48[period] * seasonal * weekend * noise, 8_000.0, 25_000.0)
    fc  = np.clip(act * (1.0 + rng.normal(0, 0.03, n)), 8_000.0, 25_000.0)

    return pd.DataFrame({
        "timestamp":          idx,
        "date":               idx.date,
        "period_no":          period + 1,
        "demand_actual_mw":   act.round(1),
        "demand_forecast_mw": fc.round(1),
        "ingestion_mode": "C",
        "source": "synthetic",
    })


def _synthetic_supply(start: date, end: date, seed: int = 42) -> pd.DataFrame:
    """
    Synthetic daily capacity-mix for Peninsular Malaysia (~26 500 MW total).
    Approximate 2026 mix: Coal 36%, Gas 40%, Hydro 15%, Solar 7%, Other 2%.
    """
    rng   = np.random.default_rng(seed + 2)
    dates = pd.date_range(start=start, end=end, freq="D")
    n     = len(dates)

    noise = rng.normal(1.0, 0.02, (n, 5))
    coal_mw  = 9_500.0  * noise[:, 0]
    gas_mw   = 10_500.0 * noise[:, 1]
    hydro_mw = 4_000.0  * noise[:, 2]
    solar_mw = 1_800.0  * noise[:, 3]
    other_mw = 700.0    * noise[:, 4]

    # Hydro seasonal uplift: wet-monsoon months (Oct-Feb) +15 %
    hydro_seasonal = np.where(np.isin(dates.month, [10, 11, 12, 1, 2]), 1.15, 0.92)
    hydro_mw *= hydro_seasonal

    total = coal_mw + gas_mw + hydro_mw + solar_mw + other_mw

    return pd.DataFrame({
        "date":                  dates.date,
        "coal_available_mw":     np.clip(coal_mw,  0, None).round(0),
        "gas_available_mw":      np.clip(gas_mw,   0, None).round(0),
        "hydro_available_mw":    np.clip(hydro_mw, 0, None).round(0),
        "solar_available_mw":    np.clip(solar_mw, 0, None).round(0),
        "other_available_mw":    np.clip(other_mw, 0, None).round(0),
        "total_available_mw":    total.round(0),
        "ingestion_mode": "C",
        "source": "synthetic",
    })


def _synthetic_gso(start: date, end: date, seed: int = 42) -> pd.DataFrame:
    """Synthetic 10-min generation profile (≈ demand + 2% losses)."""
    rng = np.random.default_rng(seed + 3)
    idx = _make_10min_index(start, end)
    n   = len(idx)

    # Expand 24-hour shape to 144 10-min periods
    _HOURLY_GEN = np.array([
        0.80, 0.79, 0.78, 0.77, 0.77, 0.78,
        0.85, 0.95, 1.05, 1.10, 1.13, 1.16,
        1.17, 1.14, 1.18, 1.22, 1.27, 1.28,
        1.20, 1.12, 1.05, 0.98, 0.92, 0.85,
    ])
    intraday = np.repeat(_HOURLY_GEN, 6)   # 144 values
    period10 = (idx.hour * 6 + idx.minute // 10).astype(int)

    weekend = 1.0 - 0.14 * (idx.dayofweek >= 5).astype(float)
    noise   = rng.normal(1.0, 0.015, n)

    gen = np.clip(16_500.0 * intraday[period10] * weekend * noise, 8_000.0, 25_000.0)

    return pd.DataFrame({
        "timestamp":     idx,
        "date":          idx.date,
        "generation_mw": gen.round(0),
        "ingestion_mode": "C",
        "source": "synthetic",
    })


def _synthetic_fuel(start: date, end: date, seed: int = 42) -> pd.DataFrame:
    """
    Synthetic monthly fuel prices (Malaysia, approximate 2024-2026 range):
    - Natural gas: MYR 32-45 / MMBtu  (post-subsidy-rationalisation regulated price)
    - Newcastle coal: USD 100-140 / tonne
    - Brent crude: USD 65-95 / barrel
    - Exchange rate: USD/MYR 4.2-4.7
    """
    rng    = np.random.default_rng(seed + 4)
    months = pd.date_range(
        start=date(start.year, start.month, 1),
        end=end,
        freq="MS",
    )
    n = len(months)

    def _rand_walk(base: float, vol: float, seed_off: int) -> np.ndarray:
        r = np.random.default_rng(seed + seed_off)
        return np.clip(base + np.cumsum(r.normal(0, vol, n)), base * 0.6, base * 1.8)

    return pd.DataFrame({
        "date":                     months.date,
        "natural_gas_myr_mmbtu":   _rand_walk(38.0, 0.5,  10).round(2),
        "coal_usd_tonne":           _rand_walk(120.0, 3.0, 11).round(2),
        "crude_oil_usd_barrel":     _rand_walk(78.0,  2.5, 12).round(2),
        "exchange_rate_usdmyr":     _rand_walk(4.45,  0.03, 13).round(4),
        "ingestion_mode": "C",
        "source": "synthetic",
    })


_SYNTHETIC_FN = {
    "smp":    _synthetic_smp,
    "demand": _synthetic_demand,
    "supply": _synthetic_supply,
    "gso":    _synthetic_gso,
    "fuel":   _synthetic_fuel,
}

# ─── Mode A helpers ───────────────────────────────────────────────────────────


def _try_singlebuyer_api(
    session: requests.Session,
    patterns: List[str],
    start: date,
    end: date,
) -> Optional[dict]:
    """
    Probe a list of candidate REST endpoints on singlebuyer.com.my.

    The public-facing pages are Angular SPA, so the underlying API paths are
    not documented. This attempts common URL conventions and returns the first
    successful JSON response.
    """
    params = {
        "startDate": start.isoformat(),
        "endDate":   end.isoformat(),
        "from":      start.strftime("%d/%m/%Y"),
        "to":        end.strftime("%d/%m/%Y"),
        "dateFrom":  start.isoformat(),
        "dateTo":    end.isoformat(),
    }
    for url in patterns:
        r = _safe_get(session, url, params=params, timeout=8)
        if r is None:
            continue
        ct = r.headers.get("Content-Type", "")
        if "json" not in ct:
            continue
        try:
            data = r.json()
            if data and isinstance(data, (list, dict)):
                log.info("SingleBuyer API responded: %s", url)
                return {"url": url, "data": data}
        except Exception:
            pass
    return None


def _ingest_smp_a(session: requests.Session, start: date, end: date) -> Optional[pd.DataFrame]:
    patterns = [
        "https://singlebuyer.com.my/api/smp/halfhourly",
        "https://singlebuyer.com.my/api/market-data/smp",
        "https://singlebuyer.com.my/api/v1/smp",
        "https://singlebuyer.com.my/webservices/smp",
        "https://singlebuyer.com.my/umbraco/api/marketdata/smp",
    ]
    result = _try_singlebuyer_api(session, patterns, start, end)
    if result is None:
        return None
    data = result["data"]
    rows = data if isinstance(data, list) else data.get("data", data.get("result", []))
    if not rows:
        return None
    df = pd.DataFrame(rows)
    df.columns = [c.lower().replace(" ", "_") for c in df.columns]
    ts_col    = next((c for c in df.columns if re.search(r"time|date|period", c)), None)
    price_col = next((c for c in df.columns if re.search(r"smp|price|value|actual", c)), None)
    if not (ts_col and price_col):
        return None
    df = df.rename(columns={ts_col: "timestamp_raw", price_col: "smp_actual_myr_mwh"})
    df["ingestion_mode"] = "A"
    df["source"] = "singlebuyer.com.my"
    return df


def _ingest_demand_a(session: requests.Session, start: date, end: date) -> Optional[pd.DataFrame]:
    patterns = [
        "https://singlebuyer.com.my/api/demand/halfhourly",
        "https://singlebuyer.com.my/api/market-data/demand",
        "https://singlebuyer.com.my/api/v1/demand",
        "https://singlebuyer.com.my/webservices/demand",
        "https://singlebuyer.com.my/umbraco/api/marketdata/demand",
    ]
    result = _try_singlebuyer_api(session, patterns, start, end)
    if result is None:
        return None
    data = result["data"]
    rows = data if isinstance(data, list) else data.get("data", data.get("result", []))
    if not rows:
        return None
    df = pd.DataFrame(rows)
    df.columns = [c.lower().replace(" ", "_") for c in df.columns]
    ts_col  = next((c for c in df.columns if re.search(r"time|date|period", c)), None)
    mw_col  = next((c for c in df.columns if re.search(r"demand|load|mw|value", c)), None)
    if not (ts_col and mw_col):
        return None
    df = df.rename(columns={ts_col: "timestamp_raw", mw_col: "demand_actual_mw"})
    df["ingestion_mode"] = "A"
    df["source"] = "singlebuyer.com.my"
    return df


def _ingest_supply_a(session: requests.Session, start: date, end: date) -> Optional[pd.DataFrame]:
    patterns = [
        "https://singlebuyer.com.my/api/supply/capacitymix",
        "https://singlebuyer.com.my/api/market-data/supply",
        "https://singlebuyer.com.my/api/v1/supply",
        "https://singlebuyer.com.my/webservices/supply",
    ]
    result = _try_singlebuyer_api(session, patterns, start, end)
    if result is None:
        return None
    data = result["data"]
    rows = data if isinstance(data, list) else data.get("data", [data])
    if not rows:
        return None
    df = pd.DataFrame(rows)
    df["ingestion_mode"] = "A"
    df["source"] = "singlebuyer.com.my"
    return df


# ── GSO scraping ──────────────────────────────────────────────────────────────

_GSO_URL = "https://www.gso.org.my/SystemData/CurrentGen.aspx"

# Matches:  05/07/2026 03:30:00 PM   or   07/05/2026 15:30:00
_GSO_TS_RE = re.compile(
    r"(\d{1,2}/\d{1,2}/\d{4}\s+\d{1,2}:\d{2}:\d{2}(?:\s*[AP]M)?)"
    r"\s*(?:</[Tt][Dd]>\s*<[Tt][Dd][^>]*>|\s*[|]\s*)"
    r"(\d{4,6})"
)


def _gso_parse_rows(rows: List[dict]) -> Optional[pd.DataFrame]:
    """Normalise raw {timestamp_raw, generation_mw_raw} rows to a clean DataFrame."""
    records = []
    for row in rows:
        ts_raw = row["timestamp_raw"].strip()
        mw_raw = row["generation_mw_raw"].strip()
        ts = None
        for fmt in (
            "%m/%d/%Y %I:%M:%S %p",
            "%d/%m/%Y %H:%M:%S",
            "%m/%d/%Y %H:%M:%S",
            "%d/%m/%Y %I:%M:%S %p",
        ):
            try:
                ts = datetime.strptime(ts_raw, fmt).replace(tzinfo=MYT)
                break
            except ValueError:
                pass
        if ts is None:
            continue
        try:
            records.append({"timestamp": ts, "generation_mw": float(mw_raw)})
        except ValueError:
            pass

    if not records:
        return None

    df = (
        pd.DataFrame(records)
        .drop_duplicates("timestamp")
        .sort_values("timestamp")
        .reset_index(drop=True)
    )
    df["date"] = df["timestamp"].dt.date
    df["ingestion_mode"] = "A"
    df["source"] = "gso.org.my"
    return df


def _gso_extract_rows_bs4(html: str) -> List[dict]:
    soup = BeautifulSoup(html, "html.parser")
    rows = []
    for table in soup.find_all("table"):
        for tr in table.find_all("tr"):
            tds = tr.find_all("td")
            if len(tds) < 2:
                continue
            ts_text = tds[0].get_text(strip=True)
            mw_text = tds[-1].get_text(strip=True)
            if re.search(r"\d{1,2}/\d{1,2}/\d{4}\s+\d{1,2}:\d{2}", ts_text) and re.match(r"\d+$", mw_text):
                rows.append({"timestamp_raw": ts_text, "generation_mw_raw": mw_text})
    return rows


def _gso_extract_rows_regex(html: str) -> List[dict]:
    matches = _GSO_TS_RE.findall(html)
    return [{"timestamp_raw": m[0], "generation_mw_raw": m[1]} for m in matches]


def _ingest_gso_a(session: requests.Session, start: date, end: date) -> Optional[pd.DataFrame]:
    """
    Scrape GSO System Generation Profile (ASP.NET WebForms page).

    Algorithm:
      1. GET the page → extract __VIEWSTATE and form field names.
      2. POST with the requested date range (DD/MM/YYYY format).
      3. Parse the returned HTML table.
      If POST fails the GET response (today's data) is returned as a fallback.
    """
    # Step 1 — GET to harvest ASP.NET hidden fields
    r_get = _safe_get(session, _GSO_URL, timeout=20)
    if r_get is None:
        log.info("GSO Mode A: gso.org.my unreachable")
        return None

    form_data: dict = {}
    from_name = "txtFrom"
    to_name   = "txtTo"

    if _HAS_BS4:
        soup = BeautifulSoup(r_get.text, "html.parser")
        for inp in soup.find_all("input"):
            name     = inp.get("name",  "")
            value    = inp.get("value", "")
            inp_type = (inp.get("type") or "text").lower()
            if inp_type == "hidden" and name:
                form_data[name] = value

        # Identify date text fields
        for inp in soup.find_all("input"):
            inp_id = (inp.get("id", "") + inp.get("name", "")).lower()
            if re.search(r"from|start|dt1|date1", inp_id):
                from_name = inp.get("name", from_name)
            elif re.search(r"\bto\b|end|dt2|date2", inp_id):
                to_name = inp.get("name", to_name)

        # Submit button
        submit_btn = None
        for btn in soup.find_all("input", type="submit"):
            submit_btn = btn
            if re.search(r"plot|search|go", (btn.get("value", "") + btn.get("id", "")).lower()):
                break
        if submit_btn:
            form_data[submit_btn.get("name", "")] = submit_btn.get("value", "Plot")
    else:
        # Extract __VIEWSTATE via regex
        for field_name in ("__VIEWSTATE", "__VIEWSTATEGENERATOR", "__EVENTVALIDATION"):
            m = re.search(
                rf'id="{re.escape(field_name)}"[^>]+value="([^"]*)"', r_get.text
            )
            if m:
                form_data[field_name] = m.group(1)

    # GSO date inputs use DD/MM/YYYY
    form_data[from_name] = start.strftime("%d/%m/%Y")
    form_data[to_name]   = end.strftime("%d/%m/%Y")

    # Step 2 — POST the form
    log.info("GSO Mode A: posting form %s → %s", start, end)
    r_post = _safe_post(session, _GSO_URL, data=form_data, timeout=30)
    html_to_parse = r_post.text if r_post else r_get.text

    # Step 3 — Parse table
    rows = _gso_extract_rows_bs4(html_to_parse) if _HAS_BS4 else _gso_extract_rows_regex(html_to_parse)
    df = _gso_parse_rows(rows)

    if df is None:
        log.warning("GSO Mode A: no generation table rows extracted from response HTML")
    return df


# ── Fuel prices — World Bank Commodity API (free, no key) ────────────────────

def _ingest_fuel_a(session: requests.Session, start: date, end: date) -> Optional[pd.DataFrame]:
    """Fetch coal and crude oil from World Bank Commodity Prices API (free)."""
    date_param = f"{start.strftime('%Y-%m')}:{end.strftime('%Y-%m')}"
    records: dict = {}

    for indicator, col in [
        ("PCOALAUUSDM", "coal_usd_tonne"),
        ("POILBREUSDM", "crude_oil_usd_barrel"),
    ]:
        r = _safe_get(
            session,
            f"https://api.worldbank.org/v2/en/indicator/{indicator}",
            params={"format": "json", "date": date_param, "per_page": 120},
            timeout=15,
        )
        if r is None:
            continue
        try:
            payload = r.json()
            if len(payload) < 2 or not payload[1]:
                continue
            for entry in payload[1]:
                val = entry.get("value")
                if val is None:
                    continue
                try:
                    d = datetime.strptime(entry["date"] + "-01", "%Y-%m-%d").date()
                    records.setdefault(d, {})[col] = float(val)
                except (ValueError, KeyError):
                    pass
            log.info("Fuel Mode A: %s → %d months", indicator, len(records))
        except Exception as exc:
            log.debug("Fuel Mode A: World Bank %s parse error: %s", indicator, exc)

    if not records:
        return None

    rows = [{"date": d, **vals, "ingestion_mode": "A", "source": "worldbank.org"}
            for d, vals in sorted(records.items())]
    return pd.DataFrame(rows)


# ─── Mode B: manual file upload ───────────────────────────────────────────────

_MODE_B_CANDIDATES: dict = {
    "smp":    ["smp_data.csv", "singlebuyer_smp.csv", "smp.csv"],
    "demand": ["demand_data.csv", "singlebuyer_demand.csv", "demand.csv"],
    "supply": ["supply_data.csv", "singlebuyer_supply.csv", "supply.csv"],
    "gso":    ["gso_generation.csv", "gso_data.csv", "gso.csv"],
    "fuel":   ["fuel_prices.csv", "fuel_data.csv", "fuel.csv"],
}


def _mode_b_path(source: str, fuel_csv: Optional[Path]) -> Optional[Path]:
    if source == "fuel" and fuel_csv and fuel_csv.exists():
        return fuel_csv
    for name in _MODE_B_CANDIDATES.get(source, []):
        p = SAMPLE_DATA_DIR / name
        if p.exists():
            return p
    return None


def _ingest_mode_b(path: Path, source: str) -> Optional[pd.DataFrame]:
    suffix = path.suffix.lower()
    try:
        if suffix in (".xlsx", ".xls"):
            df = pd.read_excel(path, engine="openpyxl")
        else:
            with open(path, encoding="utf-8-sig") as fh:
                sample = fh.read(4096)
            sep = "," if sample.count(",") >= sample.count(";") else ";"
            df = pd.read_csv(path, sep=sep, encoding="utf-8-sig")
        df["ingestion_mode"] = "B"
        df["source"] = path.name
        log.info("Mode B (%s): %d rows from %s", source, len(df), path.name)
        return df
    except Exception as exc:
        log.warning("Mode B (%s): failed to read %s: %s", source, path, exc)
        return None


# ─── Data curators ────────────────────────────────────────────────────────────

def _curate_smp(df: pd.DataFrame) -> pd.DataFrame:
    if "timestamp_raw" in df.columns and "timestamp" not in df.columns:
        df["timestamp"] = _ensure_myt(pd.to_datetime(df["timestamp_raw"], errors="coerce"))
    elif "timestamp" in df.columns:
        df["timestamp"] = _ensure_myt(df["timestamp"])

    if "timestamp" in df.columns:
        if "period_no" not in df.columns:
            df["period_no"] = df["timestamp"].dt.hour * 2 + df["timestamp"].dt.minute // 30 + 1
        if "date" not in df.columns:
            df["date"] = df["timestamp"].dt.date
        df = df.sort_values("timestamp").drop_duplicates("timestamp").reset_index(drop=True)

    for col in ("smp_actual_myr_mwh", "smp_forecast_myr_mwh"):
        if col not in df.columns:
            df[col] = np.nan
    if df["smp_forecast_myr_mwh"].isna().all() and not df["smp_actual_myr_mwh"].isna().all():
        df["smp_forecast_myr_mwh"] = df["smp_actual_myr_mwh"]

    keep = [c for c in ["timestamp", "date", "period_no",
                         "smp_actual_myr_mwh", "smp_forecast_myr_mwh",
                         "ingestion_mode", "source"] if c in df.columns]
    return df[keep].reset_index(drop=True)


def _curate_demand(df: pd.DataFrame) -> pd.DataFrame:
    if "timestamp_raw" in df.columns and "timestamp" not in df.columns:
        df["timestamp"] = _ensure_myt(pd.to_datetime(df["timestamp_raw"], errors="coerce"))
    elif "timestamp" in df.columns:
        df["timestamp"] = _ensure_myt(df["timestamp"])

    if "timestamp" in df.columns:
        if "period_no" not in df.columns:
            df["period_no"] = df["timestamp"].dt.hour * 2 + df["timestamp"].dt.minute // 30 + 1
        if "date" not in df.columns:
            df["date"] = df["timestamp"].dt.date
        df = df.sort_values("timestamp").drop_duplicates("timestamp").reset_index(drop=True)

    for col in ("demand_actual_mw", "demand_forecast_mw"):
        if col not in df.columns:
            df[col] = np.nan

    keep = [c for c in ["timestamp", "date", "period_no",
                         "demand_actual_mw", "demand_forecast_mw",
                         "ingestion_mode", "source"] if c in df.columns]
    return df[keep].reset_index(drop=True)


def _curate_supply(df: pd.DataFrame) -> pd.DataFrame:
    if "date" not in df.columns and "timestamp" in df.columns:
        df["date"] = pd.to_datetime(df["timestamp"]).dt.date
    elif "date" in df.columns:
        df["date"] = pd.to_datetime(df["date"]).dt.date

    cap_cols = ["coal_available_mw", "gas_available_mw", "hydro_available_mw",
                "solar_available_mw", "other_available_mw", "total_available_mw"]
    for col in cap_cols:
        if col not in df.columns:
            df[col] = np.nan

    if "date" in df.columns:
        df = df.sort_values("date").drop_duplicates("date").reset_index(drop=True)

    keep = [c for c in ["date"] + cap_cols + ["ingestion_mode", "source"] if c in df.columns]
    return df[keep].reset_index(drop=True)


def _curate_gso(df: pd.DataFrame) -> pd.DataFrame:
    if "timestamp" in df.columns:
        df["timestamp"] = _ensure_myt(df["timestamp"])
        if "date" not in df.columns:
            df["date"] = df["timestamp"].dt.date
        df = df.sort_values("timestamp").drop_duplicates("timestamp").reset_index(drop=True)

    if "generation_mw" not in df.columns:
        df["generation_mw"] = np.nan

    keep = [c for c in ["timestamp", "date", "generation_mw",
                         "ingestion_mode", "source"] if c in df.columns]
    return df[keep].reset_index(drop=True)


def _curate_fuel(df: pd.DataFrame) -> pd.DataFrame:
    if "date" in df.columns:
        df["date"] = pd.to_datetime(df["date"]).dt.date
        df = df.sort_values("date").drop_duplicates("date").reset_index(drop=True)

    for col in ("natural_gas_myr_mmbtu", "coal_usd_tonne",
                "crude_oil_usd_barrel", "exchange_rate_usdmyr"):
        if col not in df.columns:
            df[col] = np.nan

    keep = [c for c in ["date", "natural_gas_myr_mmbtu", "coal_usd_tonne",
                         "crude_oil_usd_barrel", "exchange_rate_usdmyr",
                         "ingestion_mode", "source"] if c in df.columns]
    return df[keep].reset_index(drop=True)


_CURATE_FN = {
    "smp":    _curate_smp,
    "demand": _curate_demand,
    "supply": _curate_supply,
    "gso":    _curate_gso,
    "fuel":   _curate_fuel,
}

_MODE_A_FN = {
    "smp":    _ingest_smp_a,
    "demand": _ingest_demand_a,
    "supply": _ingest_supply_a,
    "gso":    _ingest_gso_a,
    "fuel":   _ingest_fuel_a,
}


# ─── Data quality checks ──────────────────────────────────────────────────────

_RANGE_CHECKS: dict = {
    "smp":    [("smp_actual_myr_mwh",  0, 5_000),  ("smp_forecast_myr_mwh", 0, 5_000)],
    "demand": [("demand_actual_mw",    0, 50_000), ("demand_forecast_mw",  0, 50_000)],
    "supply": [("total_available_mw",  0, 100_000)],
    "gso":    [("generation_mw",       0, 50_000)],
    "fuel":   [("coal_usd_tonne",      0, 1_000),  ("crude_oil_usd_barrel", 0, 500)],
}


def _check_quality(df: pd.DataFrame, source: str) -> Tuple[str, List[str]]:
    warnings: List[str] = []

    if df.empty:
        return "degraded", ["DataFrame is empty — no data returned for this source"]

    # Null ratio
    null_ratio = df.isnull().mean().max()
    if null_ratio > 0.20:
        warnings.append(f"High null ratio: {null_ratio:.0%} in at least one column")
    elif null_ratio > 0.05:
        warnings.append(f"Moderate null ratio: {null_ratio:.0%}")

    # Value range
    for col, lo, hi in _RANGE_CHECKS.get(source, []):
        if col in df.columns:
            col_min = df[col].min()
            col_max = df[col].max()
            if col_min < lo or col_max > hi:
                warnings.append(
                    f"{col} outside expected [{lo}, {hi}]: actual [{col_min:.1f}, {col_max:.1f}]"
                )

    # Duplicate timestamps
    ts_col = "timestamp" if "timestamp" in df.columns else "date"
    if ts_col in df.columns:
        dups = df[ts_col].duplicated().sum()
        if dups:
            warnings.append(f"{dups} duplicate {ts_col} values after curation")

    status = (
        "ok"       if not warnings
        else "degraded" if len(warnings) >= 3
        else "warning"
    )
    return status, warnings


# ─── Output writers ───────────────────────────────────────────────────────────

def _write_raw(df: pd.DataFrame, source: str, start: date, end: date) -> Path:
    DATA_RAW_DIR.mkdir(parents=True, exist_ok=True)
    path = DATA_RAW_DIR / f"{source}_raw_{start}_{end}.csv"
    # Serialise tz-aware timestamps as ISO strings so CSV is portable
    df_out = df.copy()
    for col in df_out.select_dtypes(include=["datetimetz"]).columns:
        df_out[col] = df_out[col].dt.strftime("%Y-%m-%dT%H:%M:%S%z")
    df_out.to_csv(path, index=False, encoding="utf-8")
    log.info("Raw  → %s", path.relative_to(PROJECT_ROOT))
    return path


def _write_curated(df: pd.DataFrame, source: str, start: date, end: date) -> Path:
    DATA_CURATED_DIR.mkdir(parents=True, exist_ok=True)
    stem    = f"{source}_curated_{start}_{end}"
    csv_out = DATA_CURATED_DIR / f"{stem}.csv"
    pq_out  = DATA_CURATED_DIR / f"{stem}.parquet"

    df_csv = df.copy()
    for col in df_csv.select_dtypes(include=["datetimetz"]).columns:
        df_csv[col] = df_csv[col].dt.strftime("%Y-%m-%dT%H:%M:%S%z")
    df_csv.to_csv(csv_out, index=False, encoding="utf-8")
    df.to_parquet(pq_out, index=False, engine="pyarrow")
    log.info("Curated → %s  |  %s", csv_out.relative_to(PROJECT_ROOT),
             pq_out.relative_to(PROJECT_ROOT))
    return csv_out


def _write_status(statuses: List[IngestionStatus], start: date, end: date) -> None:
    (PROJECT_ROOT / "data").mkdir(parents=True, exist_ok=True)
    payload = {
        "generated_at": datetime.now(tz=MYT).isoformat(),
        "date_range": {"start": str(start), "end": str(end)},
        "sources": [asdict(s) for s in statuses],
    }
    with open(DATA_STATUS_FILE, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2, default=str)
    log.info("Status → %s", DATA_STATUS_FILE.relative_to(PROJECT_ROOT))


# ─── Per-source orchestration ─────────────────────────────────────────────────

def _mode_desc(mode: str) -> str:
    return {
        "A": "Direct HTTP ingestion (REST API or HTML scraping)",
        "B": "Manual CSV/XLSX file upload from sample-data/",
        "C": "Synthetic realistic data (demo / offline fallback)",
    }.get(mode, "Unknown")


def _run_source(
    source: str,
    start: date,
    end: date,
    mode: str,
    session: requests.Session,
    fuel_csv: Optional[Path],
    seed: int,
) -> Tuple[pd.DataFrame, IngestionStatus]:
    meta      = SOURCE_META[source]
    mode_used = "N/A"
    warnings: List[str] = []
    error: Optional[str] = None
    df: Optional[pd.DataFrame] = None

    now_iso = datetime.now(tz=MYT).isoformat()

    # ── Mode A ────────────────────────────────────────────────────────────────
    if mode in ("auto", "A"):
        try:
            df = _MODE_A_FN[source](session, start, end)
        except Exception as exc:
            log.warning("[%s] Mode A error: %s", source, exc)
            warnings.append(f"Mode A error: {exc}")
            df = None

        if df is not None and not df.empty:
            mode_used = "A"
            log.info("[%s] Mode A: %d rows ingested", source, len(df))
        else:
            log.info("[%s] Mode A returned no data%s", source,
                     "" if mode == "auto" else " — failing as requested")
            if mode == "A":
                error = "Mode A forced but returned no data"
            df = None

    # ── Mode B ────────────────────────────────────────────────────────────────
    if df is None and mode in ("auto", "B"):
        b_path = _mode_b_path(source, fuel_csv)
        if b_path:
            try:
                df_b = _ingest_mode_b(b_path, source)
                if df_b is not None and not df_b.empty:
                    df = df_b
                    mode_used = "B"
            except Exception as exc:
                log.warning("[%s] Mode B error: %s", source, exc)
                warnings.append(f"Mode B error: {exc}")
        else:
            if mode == "B":
                error = "Mode B forced but no file found in sample-data/"

    # ── Mode C ────────────────────────────────────────────────────────────────
    if df is None and mode in ("auto", "C"):
        try:
            df = _SYNTHETIC_FN[source](start, end, seed=seed)
            mode_used = "C"
            warnings.append(
                "Synthetic data in use — replace with live ingestion for production"
            )
            log.info("[%s] Mode C: generated %d synthetic rows", source, len(df))
        except Exception as exc:
            error = f"Mode C synthetic generation failed: {exc}"
            log.error("[%s] %s", source, error)

    # ── Curate & persist ──────────────────────────────────────────────────────
    if df is None or df.empty:
        df = pd.DataFrame()
        q_status = "degraded"
        error = error or "All ingestion modes returned empty data"
    else:
        df = _CURATE_FN[source](df)
        _write_raw(df, source, start, end)
        _write_curated(df, source, start, end)
        q_status, q_warns = _check_quality(df, source)
        warnings.extend(q_warns)

    return df, IngestionStatus(
        source=source,
        name=meta["name"],
        url=meta["url"],
        last_ingested=now_iso,
        row_count=len(df),
        ingestion_mode=mode_used,
        mode_description=_mode_desc(mode_used),
        data_quality_status=q_status,
        warnings=warnings,
        error=error,
    )


# ─── Main orchestration ───────────────────────────────────────────────────────

def run_ingestion(
    start: date,
    end: date,
    sources: List[str],
    mode: str = "auto",
    fuel_csv: Optional[Path] = None,
    seed: int = 42,
) -> dict:
    """
    Ingest all requested sources and write outputs to data/.

    Returns a mapping {source_name: curated_DataFrame}.
    One source failing never blocks the others.
    """
    session   = make_session()
    statuses: List[IngestionStatus] = []
    results:  dict = {}

    sep = "=" * 62
    for src in sources:
        log.info("\n%s\n[%s]  mode=%s\n%s", sep, src.upper(), mode, sep)
        try:
            df, status = _run_source(src, start, end, mode, session, fuel_csv, seed)
            results[src] = df
            statuses.append(status)
        except Exception as exc:
            log.error("[%s] Unexpected error: %s", src, exc, exc_info=True)
            statuses.append(IngestionStatus(
                source=src,
                name=SOURCE_META[src]["name"],
                url=SOURCE_META[src]["url"],
                last_ingested=datetime.now(tz=MYT).isoformat(),
                row_count=0,
                ingestion_mode="N/A",
                mode_description="Unexpected failure",
                data_quality_status="degraded",
                error=str(exc),
            ))

    _write_status(statuses, start, end)

    # Print summary table
    log.info("\n── Ingestion Summary (%s → %s) %s", start, end, "─" * 20)
    for s in statuses:
        icon = "✓" if s.data_quality_status == "ok" else (
               "⚠" if s.data_quality_status == "warning" else "✗")
        log.info("  %s  %-42s mode=%s  rows=%6d  %s",
                 icon, s.name, s.ingestion_mode, s.row_count, s.data_quality_status)
        for w in s.warnings:
            log.warning("       ↳ %s", w)
    log.info("  Status file: %s", DATA_STATUS_FILE)

    return results


# ─── CLI ──────────────────────────────────────────────────────────────────────

def main() -> int:
    ap = argparse.ArgumentParser(
        description="Ingest Malaysian energy market data (SMP, Demand, Supply, GSO, Fuel)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
examples:
  python ml/ingest_public_data.py
  python ml/ingest_public_data.py --start 2026-04-01 --end 2026-05-07
  python ml/ingest_public_data.py --sources smp demand gso
  python ml/ingest_public_data.py --fuel-csv sample-data/fuel_prices.csv
  python ml/ingest_public_data.py --mode C          # force synthetic for all
  python ml/ingest_public_data.py --mode A --sources gso  # direct HTTP only
        """,
    )
    today = date.today()
    ap.add_argument("--start",    default=str(today - timedelta(days=6)),
                    help="Start date YYYY-MM-DD (default: 7 days ago)")
    ap.add_argument("--end",      default=str(today),
                    help="End date YYYY-MM-DD (default: today)")
    ap.add_argument("--sources",  nargs="+", choices=ALL_SOURCES, default=ALL_SOURCES,
                    metavar="SOURCE",
                    help=f"Sources to ingest (default: all). Choices: {ALL_SOURCES}")
    ap.add_argument("--mode",     choices=["auto", "A", "B", "C"], default="auto",
                    help="Ingestion mode: auto (A→B→C), A=HTTP, B=file, C=synthetic")
    ap.add_argument("--fuel-csv", type=Path, default=None,
                    help="Path to manual fuel price CSV (enables Mode B for fuel)")
    ap.add_argument("--seed",     type=int, default=42,
                    help="RNG seed for synthetic data (default: 42)")
    ap.add_argument("--verbose",  action="store_true",
                    help="Enable DEBUG-level logging")

    args = ap.parse_args()

    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)

    if not _HAS_BS4:
        log.warning(
            "beautifulsoup4 not installed — GSO HTML scraping will use regex fallback. "
            "Install with: pip install beautifulsoup4"
        )

    try:
        start = date.fromisoformat(args.start)
        end   = date.fromisoformat(args.end)
    except ValueError as exc:
        log.error("Invalid date format: %s", exc)
        return 1

    if start > end:
        log.error("--start (%s) must be on or before --end (%s)", start, end)
        return 1

    if (end - start).days > 365:
        log.warning("Date range > 365 days — ingestion may be slow or hit rate limits.")

    log.info("SMP Forecast IQ — Data Ingestion Pipeline")
    log.info("  Range  : %s → %s  (%d days)", start, end, (end - start).days + 1)
    log.info("  Sources: %s", ", ".join(args.sources))
    log.info("  Mode   : %s", args.mode)
    log.info("  Output : %s", PROJECT_ROOT / "data")

    run_ingestion(
        start=start,
        end=end,
        sources=args.sources,
        mode=args.mode,
        fuel_csv=args.fuel_csv,
        seed=args.seed,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())


# ─── LEGACY STUBS (kept for backwards compatibility with existing callers) ─────
# The original EIA/ERCOT-focused functions below are replaced by the Malaysian
# market implementation above. Remove in a future cleanup pass.

def fetch_eia_electricity_prices(  # noqa: E302  (legacy stub)
    api_key: str,
    region: str,
    start: date,
    end: date,
) -> pd.DataFrame:
    """
    Fetch hourly wholesale electricity prices from EIA API v2.

    EIA endpoint: /electricity/rto/region-data/data/
    Frequency: hourly

    TODO: Map region codes to EIA respondent codes (ERCO, PJM, CISO, MISO, NYIS)
    TODO: Handle pagination for multi-year date ranges
    """
    region_code_map = {
        "ERCOT": "ERCO",
        "PJM": "PJM",
        "CAISO": "CISO",
        "MISO": "MISO",
        "NYISO": "NYIS",
    }

    respondent = region_code_map.get(region)
    if not respondent:
        raise ValueError(f"Unsupported region: {region}")

    url = f"{EIA_API_BASE}/electricity/rto/region-data/data/"
    params = {
        "api_key": api_key,
        "frequency": "hourly",
        "data[0]": "value",
        "facets[respondent][]": respondent,
        "facets[type][]": "D",  # Demand (load)
        "start": start.strftime("%Y-%m-%dT00"),
        "end": end.strftime("%Y-%m-%dT23"),
        "sort[0][column]": "period",
        "sort[0][direction]": "asc",
        "length": 5000,
    }

    log.info(f"Fetching EIA data for {region} ({respondent})...")
    # TODO: Uncomment when EIA API key is configured
    # response = requests.get(url, params=params, timeout=30)
    # response.raise_for_status()
    # data = response.json()["response"]["data"]
    # df = pd.DataFrame(data)
    # return df

    # Placeholder — return empty DataFrame until API key is set
    log.warning("EIA_API_KEY not set — returning empty DataFrame")
    return pd.DataFrame(columns=["period", "value", "respondent"])


# ─── Weather Data (Open-Meteo, free) ─────────────────────────────────────────

def fetch_weather_data(region: str, start: date, end: date) -> pd.DataFrame:
    """
    Fetch hourly weather data from Open-Meteo (free, no API key required).

    Features fetched:
    - temperature_2m (°C → converted to °F)
    - wind_speed_10m (m/s)
    - direct_radiation (W/m²) — solar proxy
    - precipitation (mm)

    TODO: Add cloud cover for solar generation proxy
    TODO: Consider upgrading to NOAA GridMET for higher resolution
    """
    coords = REGION_COORDS.get(region, REGION_COORDS["ERCOT"])

    url = OPEN_METEO_BASE
    params = {
        "latitude": coords["lat"],
        "longitude": coords["lon"],
        "hourly": "temperature_2m,wind_speed_10m,direct_radiation,precipitation",
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "timezone": "UTC",
    }

    log.info(f"Fetching weather data for {region} ({coords})...")
    try:
        response = requests.get(url, params=params, timeout=30)
        response.raise_for_status()
        data = response.json()["hourly"]
        df = pd.DataFrame(data)
        df["timestamp"] = pd.to_datetime(df["time"], utc=True)
        df["temperature_f"] = df["temperature_2m"] * 9 / 5 + 32
        df.drop(columns=["time", "temperature_2m"], inplace=True)
        log.info(f"Fetched {len(df)} weather records for {region}")
        return df
    except Exception as e:
        log.error(f"Weather fetch failed: {e}")
        return pd.DataFrame()


# ─── Natural Gas Prices (EIA Henry Hub) ──────────────────────────────────────

def fetch_gas_prices(api_key: str, start: date, end: date) -> pd.DataFrame:
    """
    Fetch Henry Hub natural gas spot prices from EIA.

    EIA series: NG.RNGWHHD.D (daily Henry Hub spot price $/MMBtu)

    TODO: Fetch from EIA v2 API: /natural-gas/pri/sum/data/
    TODO: Forward-fill weekends and holidays for hourly merge
    """
    log.warning("Gas price fetch not yet implemented — will use synthetic fallback")
    # TODO: Implement EIA natural gas API call
    return pd.DataFrame(columns=["date", "henry_hub_price"])


# ─── Save to Parquet ──────────────────────────────────────────────────────────

def save_dataset(df: pd.DataFrame, name: str, region: str) -> Path:
    """Save a dataframe as Parquet to the raw data directory."""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUTPUT_DIR / f"{name}_{region}_{datetime.utcnow().strftime('%Y%m%d')}.parquet"
    df.to_parquet(path, index=False)
    log.info(f"Saved {len(df)} rows to {path}")
    return path


# ─── CLI Entry Point ──────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="Ingest public energy market data")
    parser.add_argument("--region", default="ERCOT", choices=list(REGION_COORDS.keys()))
    parser.add_argument("--start", type=date.fromisoformat, default=date(2024, 1, 1))
    parser.add_argument("--end", type=date.fromisoformat, default=date.today())
    args = parser.parse_args()

    eia_key = os.environ.get("EIA_API_KEY", "")

    # Fetch all datasets
    prices_df = fetch_eia_electricity_prices(eia_key, args.region, args.start, args.end)
    weather_df = fetch_weather_data(args.region, args.start, args.end)
    gas_df = fetch_gas_prices(eia_key, args.start, args.end)

    # Save
    if not prices_df.empty:
        save_dataset(prices_df, "smp_prices", args.region)
    if not weather_df.empty:
        save_dataset(weather_df, "weather", args.region)
    if not gas_df.empty:
        save_dataset(gas_df, "gas_prices", args.region)

    log.info("Ingestion complete.")


if __name__ == "__main__":
    main()
