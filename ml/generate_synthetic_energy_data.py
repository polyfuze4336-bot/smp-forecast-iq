"""
generate_synthetic_energy_data.py — Synthetic Peninsular Malaysia NEM market data

Generates realistic half-hourly electricity market data calibrated to the
Malaysian Single Buyer / GSO operating environment, including:

  • Half-hourly timestamps in MYT (UTC+8), 48 periods per day
  • SMP in RM/MWh driven by demand, reserve margin, fuel costs, and mix
  • Actual & forecast variants with realistic forecast error
  • Full generation mix: coal, gas, hydro, solar, other
  • Fuel price indices for coal, gas, and oil (monthly random walk)
  • Weather proxies: temperature (°C) and rainfall (mm/hr) for Peninsular MY
  • Malaysia public holidays 2023–2026 (Federal + key state holidays)
  • Controlled scarcity spike events (~0.3% of periods)

Target statistical profile (calibrated to 2023–2026 range):
  SMP:     mean ~260 RM/MWh | peak ~380 | off-peak ~155 | spikes to 1800
  Demand:  mean ~16,500 MW  | peak ~22,000 | overnight ~13,000
  Capacity: ~27,000 MW available
  Reserve margin: typically 20–45%

Output (always written, regardless of --years or --freq):
  data/raw/synthetic_energy_market_data.csv
  data/curated/energy_market_features.parquet

Additional per-frequency files (for legacy callers):
  sample-data/synthetic_smp_malaysia_<freq>.csv
  sample-data/synthetic_smp_malaysia_<freq>.parquet

Usage:
  python ml/generate_synthetic_energy_data.py
  python ml/generate_synthetic_energy_data.py --years 5 --seed 123
  python ml/generate_synthetic_energy_data.py --freq hourly --years 3
"""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger(__name__)

MYT = ZoneInfo("Asia/Kuala_Lumpur")

PROJECT_ROOT = Path(__file__).parent.parent
RAW_DIR      = PROJECT_ROOT / "data" / "raw"
CURATED_DIR  = PROJECT_ROOT / "data" / "curated"
SAMPLE_DIR   = PROJECT_ROOT / "sample-data"

# ─── Malaysia Public Holidays (Federal + key nationwide dates 2023-2026) ──────
# Covers: New Year, Thaipusam, Federal Territory Day, Chinese New Year (2 days),
# Labour Day, Wesak, Hari Raya Puasa (2 days), Yang di-Pertuan Agong's Birthday,
# Hari Raya Haji, Maal Hijrah, National Day, Malaysia Day,
# Prophet's Birthday, Christmas, Deepavali.
# Dates shift yearly; this set is illustrative but plausible.

_MY_PUBLIC_HOLIDAYS: set[date] = {
    # 2023
    date(2023, 1, 1),  date(2023, 1, 22), date(2023, 1, 23),
    date(2023, 2, 1),  date(2023, 1, 18),
    date(2023, 4, 22), date(2023, 4, 23),
    date(2023, 5, 1),  date(2023, 5, 4),
    date(2023, 6, 28), date(2023, 6, 29),
    date(2023, 7, 19), date(2023, 7, 29),
    date(2023, 8, 31), date(2023, 9, 16),
    date(2023, 9, 28), date(2023, 10, 14),
    date(2023, 11, 13), date(2023, 12, 25),
    # 2024
    date(2024, 1, 1),  date(2024, 1, 25),
    date(2024, 2, 1),  date(2024, 2, 10), date(2024, 2, 11),
    date(2024, 3, 28), date(2024, 4, 10), date(2024, 4, 11),
    date(2024, 5, 1),  date(2024, 5, 22),
    date(2024, 6, 17),
    date(2024, 7, 7),  date(2024, 7, 22),
    date(2024, 8, 31), date(2024, 9, 16),
    date(2024, 10, 31), date(2024, 11, 2),
    date(2024, 12, 25),
    # 2025
    date(2025, 1, 1),  date(2025, 1, 29), date(2025, 1, 30),
    date(2025, 2, 1),  date(2025, 2, 11),
    date(2025, 3, 31), date(2025, 4, 1),
    date(2025, 5, 1),  date(2025, 5, 12),
    date(2025, 6, 6),  date(2025, 6, 7),
    date(2025, 6, 28),
    date(2025, 7, 26),
    date(2025, 8, 31), date(2025, 9, 16),
    date(2025, 9, 5),  date(2025, 10, 20),
    date(2025, 12, 25),
    # 2026
    date(2026, 1, 1),  date(2026, 1, 17), date(2026, 1, 28), date(2026, 1, 29),
    date(2026, 2, 1),
    date(2026, 3, 20), date(2026, 3, 21),
    date(2026, 5, 1),  date(2026, 5, 2),
    date(2026, 5, 27), date(2026, 5, 28),
    date(2026, 6, 13),
    date(2026, 7, 15),
    date(2026, 8, 31), date(2026, 9, 16),
    date(2026, 10, 9),
    date(2026, 12, 25),
}

# ─── 48-period intraday shapes (indices 0–47 = half-hour 0:00–23:30 MYT) ──────
# Calibrated to Peninsular Malaysia demand / SMP profile.

# Relative demand shape (normalised to 1.0 = average)
_DEMAND_SHAPE_48 = np.array([
    # 00:00–05:30  overnight low
    0.80, 0.79, 0.78, 0.77, 0.77, 0.77, 0.78, 0.79, 0.80, 0.81, 0.83, 0.86,
    # 06:00–09:30  morning ramp
    0.92, 0.97, 1.02, 1.06, 1.09, 1.10, 1.12, 1.13,
    # 10:00–11:30  mid-morning plateau
    1.15, 1.16, 1.17, 1.17,
    # 12:00–13:30  lunch dip
    1.15, 1.13, 1.11, 1.13,
    # 14:00–17:30  afternoon peak (highest in tropical climate)
    1.17, 1.22, 1.26, 1.28, 1.28, 1.27, 1.25, 1.22,
    # 18:00–21:30  evening residential peak
    1.18, 1.12, 1.06, 1.00, 0.96, 0.92, 0.88, 0.85,
    # 22:00–23:30  late night
    0.83, 0.82, 0.81, 0.80,
], dtype=float)

# SMP base shape (normalised)
_SMP_SHAPE_48 = np.array([
    0.62, 0.60, 0.58, 0.57, 0.57, 0.57, 0.58, 0.59, 0.60, 0.62, 0.64, 0.67,
    0.75, 0.83, 0.92, 1.00, 1.05, 1.08, 1.10, 1.12,
    1.15, 1.18, 1.18, 1.17,
    1.15, 1.12, 1.10, 1.12,
    1.20, 1.30, 1.38, 1.45, 1.48, 1.50, 1.48, 1.42,
    1.30, 1.22, 1.15, 1.08, 1.00, 0.93, 0.87, 0.82,
    0.78, 0.74, 0.70, 0.67,
], dtype=float)

# Solar irradiance shape (0 at night; peaks around period 28 = 14:00 MYT)
_SOLAR_SHAPE_48 = np.array([
    0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,   # 00:00–05:30 dark
    0.05, 0.20, 0.45, 0.70, 0.87, 0.95, 0.97, 0.98,  # 06:00–09:30
    0.98, 0.97, 0.95, 0.90,                             # 10:00–11:30
    0.85, 0.80, 0.78, 0.82,                             # 12:00–13:30 (midday cloud)
    0.90, 0.95, 0.93, 0.88, 0.80, 0.65, 0.45, 0.25,   # 14:00–17:30
    0.05, 0, 0, 0, 0, 0, 0, 0,                         # 18:00–21:30
    0, 0, 0, 0,                                         # 22:00–23:30
], dtype=float)

# ─── Monthly calibration factors ──────────────────────────────────────────────
# Peninsular Malaysia has two monsoon seasons:
#   Northeast monsoon: Nov–Mar → higher rainfall, lower solar, higher industrial
#   Southwest monsoon: May–Sep → drier, higher cooling load, peak demand
_MONTHLY_DEMAND = np.array([
    1.02, 1.01, 1.00, 0.99, 1.01, 1.03,   # Jan–Jun
    1.05, 1.06, 1.04, 1.02, 1.00, 1.01,   # Jul–Dec
])

_MONTHLY_SMP    = np.array([
    1.03, 1.02, 1.00, 1.00, 1.02, 1.05,
    1.07, 1.08, 1.05, 1.02, 0.99, 1.01,
])

# Hydro is higher during northeast monsoon (Nov–Mar)
_MONTHLY_HYDRO  = np.array([
    1.15, 1.18, 1.12, 1.00, 0.92, 0.88,
    0.88, 0.87, 0.90, 0.95, 1.05, 1.12,
])

# Solar is attenuated by cloud cover during monsoon months
_MONTHLY_SOLAR  = np.array([
    0.75, 0.78, 0.85, 0.90, 0.95, 0.95,
    0.95, 0.93, 0.90, 0.87, 0.80, 0.75,
])

# Tropical temperature (°C): 26–34°C year-round, slightly cooler in monsoon
_MONTHLY_TEMP_MEAN = np.array([
    28.0, 28.5, 29.0, 30.0, 31.0, 31.5,
    31.5, 31.0, 30.5, 29.5, 28.5, 28.0,
])

# Rainfall (mm/hr) proxy: higher in monsoon
_MONTHLY_RAIN_MEAN = np.array([
    2.5, 2.0, 1.8, 1.5, 1.3, 1.2,
    1.0, 1.0, 1.2, 1.5, 2.5, 3.0,
])

# ─── Generation mix percentages (approximate 2023-2026 MY NEM) ────────────────
# coal ≈35%, gas ≈40%, hydro ≈15%, solar ≈7%, other ≈3%
# These are mean values; actuals vary with season and dispatch schedule.
_MIX_COAL  = 0.355
_MIX_GAS   = 0.400
_MIX_HYDRO = 0.150
_MIX_SOLAR = 0.070
_MIX_OTHER = 0.025

# Total installed / available capacity (MW)
_CAPACITY_MEAN   = 27_000.0
_DEMAND_MEAN     = 16_500.0   # mean system demand (MW)
_SMP_MEAN        = 260.0      # mean SMP (RM/MWh)
_SMP_FLOOR       = 35.0       # regulatory minimum
_SMP_CAP         = 1_800.0    # regulatory cap (scarcity events)


# ─── Helpers ──────────────────────────────────────────────────────────────────

def _mean_rev_walk(
    rng: np.random.Generator,
    n: int,
    start: float,
    mean: float,
    vol: float,
    kappa: float = 0.03,   # speed of mean reversion
) -> np.ndarray:
    """Ornstein–Uhlenbeck discrete-time mean-reverting random walk."""
    series = np.empty(n)
    series[0] = start
    for i in range(1, n):
        series[i] = series[i - 1] + kappa * (mean - series[i - 1]) + vol * rng.standard_normal()
    return series


def _holiday_mask(idx: pd.DatetimeIndex) -> np.ndarray:
    """Boolean array: True where the period falls on a Malaysian public holiday."""
    dates = idx.date
    return np.array([d in _MY_PUBLIC_HOLIDAYS for d in dates], dtype=bool)


def _forecast_error(rng: np.random.Generator, n: int,
                    base: np.ndarray, vol_pct: float = 0.04) -> np.ndarray:
    """
    Generate a forecast series from actuals with realistic autocorrelated error.
    vol_pct: forecast standard deviation as fraction of local value (default 4%).
    """
    noise = rng.normal(0, vol_pct, n)
    # Autocorrelate the error (AR1 with φ ≈ 0.6) so consecutive errors are correlated
    for i in range(1, n):
        noise[i] = 0.6 * noise[i - 1] + noise[i] * 0.8
    return np.maximum(base * (1.0 + noise), 0.0)


# ─── Core generator ──────────────────────────────────────────────────────────

def generate_dataset(years: int = 3, freq: str = "30min", seed: int = 42) -> pd.DataFrame:
    """
    Generate a synthetic half-hourly (or hourly) Malaysia NEM dataset.

    Parameters
    ----------
    years : int
        Number of years of historical data to generate. Default 3.
    freq  : str
        Pandas frequency string. "30min" (default) or "1h".
    seed  : int
        RNG seed for reproducibility.

    Returns
    -------
    pd.DataFrame with columns:
        timestamp, smp_rm_per_mwh, forecast_smp_rm_per_mwh,
        demand_mw, forecast_demand_mw, available_capacity_mw, generation_mw,
        reserve_margin_pct,
        coal_generation_mw, gas_generation_mw, hydro_generation_mw,
        solar_generation_mw, other_generation_mw,
        coal_price_index, gas_price_index, oil_price_index,
        is_weekend, is_public_holiday,
        hour, day_of_week, month, peak_period,
        temperature_proxy, rainfall_proxy
    """
    rng = np.random.default_rng(seed)

    # ── Timestamps ────────────────────────────────────────────────────────────
    end_dt   = datetime(2026, 5, 7, 23, 30)   # dataset ends on generation date
    start_dt = datetime(end_dt.year - years, end_dt.month, end_dt.day, 0, 0)

    idx = pd.date_range(start=start_dt, end=end_dt, freq=freq, tz="Asia/Kuala_Lumpur")
    n   = len(idx)
    log.info("Generating %s records  [%s → %s]  freq=%s", f"{n:,}", start_dt.date(), end_dt.date(), freq)

    # ── Time-feature arrays ───────────────────────────────────────────────────
    hours   = idx.hour.to_numpy()
    minutes = idx.minute.to_numpy()
    dows    = idx.dayofweek.to_numpy()       # 0=Mon…6=Sun
    months  = idx.month.to_numpy()           # 1–12
    days    = np.array([dt.date() for dt in idx])

    # half-hour period index 0–47 (or 0–23 if hourly)
    if freq == "30min":
        period_idx = hours * 2 + minutes // 30
        _D48_local = _DEMAND_SHAPE_48
        _S48_local = _SMP_SHAPE_48
        _SOL_local = _SOLAR_SHAPE_48
    else:
        period_idx = hours
        # downsample 48-element shapes to 24-element for hourly mode
        _D48_local = np.array([(_DEMAND_SHAPE_48[i*2] + _DEMAND_SHAPE_48[i*2+1]) / 2 for i in range(24)])
        _S48_local = np.array([(_SMP_SHAPE_48[i*2]    + _SMP_SHAPE_48[i*2+1])    / 2 for i in range(24)])
        _SOL_local = np.array([(_SOLAR_SHAPE_48[i*2]  + _SOLAR_SHAPE_48[i*2+1])  / 2 for i in range(24)])

    demand_shape = _D48_local[period_idx]
    smp_shape    = _S48_local[period_idx]
    solar_shape  = _SOL_local[period_idx]

    monthly_demand = _MONTHLY_DEMAND[months - 1]
    monthly_smp    = _MONTHLY_SMP[months - 1]
    monthly_hydro  = _MONTHLY_HYDRO[months - 1]
    monthly_solar  = _MONTHLY_SOLAR[months - 1]

    # ── Calendar flags ────────────────────────────────────────────────────────
    is_weekend  = (dows >= 5).astype(np.int8)
    is_holiday  = _holiday_mask(idx).astype(np.int8)
    # peak_period: 08:00–22:00 weekday, not holiday
    is_peak     = ((hours >= 8) & (hours < 22) & (dows < 5) & (is_holiday == 0)).astype(np.int8)
    # Effective day-type discount: weekends and holidays reduce demand ~14%
    day_factor  = np.where((is_weekend == 1) | (is_holiday == 1), 0.86, 1.0)

    # ── Weather proxies ───────────────────────────────────────────────────────
    temp_base   = _MONTHLY_TEMP_MEAN[months - 1]
    temp_diurnal = 2.5 * np.sin(np.pi * (hours - 5) / 12.0)  # peaks at 17:00
    temp_noise  = rng.normal(0, 0.8, n)
    temperature = np.clip(temp_base + temp_diurnal + temp_noise, 22.0, 40.0)

    rain_base   = _MONTHLY_RAIN_MEAN[months - 1]
    rain_events = (rng.random(n) < 0.12).astype(float)   # ~12% of periods have rain
    rain_amount = rng.exponential(1.5, n)
    rainfall    = rain_base + rain_events * rain_amount
    # During rain periods, solar is attenuated and cooling load drops slightly
    rain_solar_att = 1.0 - 0.55 * rain_events

    # ── Fuel price indices (monthly random walk, base = 100) ─────────────────
    n_months   = years * 12 + 3
    coal_idx   = _mean_rev_walk(rng, n_months, 100.0, 100.0, 2.5,  kappa=0.05)
    gas_idx    = _mean_rev_walk(rng, n_months, 100.0, 100.0, 3.0,  kappa=0.04)
    oil_idx    = _mean_rev_walk(rng, n_months, 100.0, 100.0, 3.5,  kappa=0.03)
    coal_idx   = np.clip(coal_idx, 60.0, 200.0)
    gas_idx    = np.clip(gas_idx,  60.0, 200.0)
    oil_idx    = np.clip(oil_idx,  60.0, 200.0)

    # Map each timestamp to a monthly fuel index
    ref_year = start_dt.year; ref_month = start_dt.month
    month_offsets = (idx.year - ref_year) * 12 + (idx.month - ref_month)
    month_offsets = np.clip(month_offsets, 0, n_months - 1)
    coal_price_idx = coal_idx[month_offsets].round(2)
    gas_price_idx  = gas_idx[month_offsets].round(2)
    oil_price_idx  = oil_idx[month_offsets].round(2)

    # Combined fuel pressure: deviation from 100 inflates SMP
    fuel_pressure = (
        0.45 * (gas_price_idx  - 100.0)   # gas is the marginal fuel ~40% of time
        + 0.35 * (coal_price_idx - 100.0)
        + 0.20 * (oil_price_idx  - 100.0)
    )  # range roughly -30 to +30 RM/MWh

    # ── Available capacity (slowly varying with outages) ───────────────────────
    # Planned outages cluster in Q1 (low demand), random forced outages year-round
    outage_planned  = 1_000.0 * np.sin(np.pi * (months - 1) / 6.0)   # seasonal
    outage_forced   = _mean_rev_walk(rng, n, 300.0, 300.0, 150.0, kappa=0.01)
    available_cap   = np.clip(
        _CAPACITY_MEAN - outage_planned - np.clip(outage_forced, 0, 3_000),
        18_000.0, 31_000.0,
    ).round(0)

    # ── Demand  ────────────────────────────────────────────────────────────────
    # Base demand × intraday shape × monthly × day-type × temperature effect
    temp_demand_effect = np.clip((temperature - 29.0) * 120.0, -1_500.0, 2_500.0)
    demand_noise       = rng.normal(0, 200.0, n)

    demand = (
        _DEMAND_MEAN * demand_shape * monthly_demand * day_factor
        + temp_demand_effect
        + demand_noise
    )
    demand = np.clip(demand, 9_000.0, 24_000.0).round(1)

    forecast_demand = _forecast_error(rng, n, demand, vol_pct=0.025).round(1)

    # ── Generation mix ─────────────────────────────────────────────────────────
    # Generation must balance demand (small losses ≈ 1.5%)
    generation = demand * 1.015   # system losses

    # Hydro: seasonal variation + some randomness
    hydro_base   = generation * _MIX_HYDRO * monthly_hydro
    hydro_noise  = rng.normal(1.0, 0.08, n)
    hydro_gen    = np.clip(hydro_base * hydro_noise, 0, 4_500.0)

    # Solar: irradiance shape × monthly cloud factor × rain attenuation
    solar_installed = 2_500.0   # MW installed (growing from ~800 in 2023 to ~2500 in 2026)
    # Linear growth of installed capacity over the dataset period
    year_frac    = (idx.year - start_dt.year + (idx.month - start_dt.month) / 12.0)
    solar_growth = np.clip(0.6 + 0.4 * year_frac / years, 0.6, 1.0)
    solar_gen    = np.clip(
        solar_installed * solar_shape * monthly_solar * rain_solar_att * solar_growth
        + rng.normal(0, 30, n),
        0.0, solar_installed,
    )

    # Gas: fills the swing position after hydro and solar are dispatched
    residual_after_re = generation - hydro_gen - solar_gen
    gas_gen  = np.clip(residual_after_re * (_MIX_GAS / (_MIX_COAL + _MIX_GAS + _MIX_OTHER))
                       + rng.normal(0, 200, n), 0, 13_000.0)
    coal_gen = np.clip(residual_after_re - gas_gen
                       - generation * _MIX_OTHER + rng.normal(0, 150, n),
                       0, 12_000.0)
    other_gen = np.clip(generation * _MIX_OTHER + rng.normal(0, 50, n), 0, 1_200.0)

    # Re-balance to ensure total equals generation (numerical consistency)
    total_gen    = coal_gen + gas_gen + hydro_gen + solar_gen + other_gen
    scale        = generation / np.where(total_gen > 0, total_gen, 1.0)
    coal_gen    *= scale; gas_gen    *= scale
    hydro_gen   *= scale; solar_gen  *= scale; other_gen *= scale

    # ── Reserve margin ─────────────────────────────────────────────────────────
    reserve_margin = np.clip(
        (available_cap - demand) / available_cap * 100.0, 0.0, 80.0
    ).round(2)

    # ── SMP  ───────────────────────────────────────────────────────────────────
    # Physics-inspired pricing model:
    #   SMP = base_shape × monthly × day-type
    #         − reserve discount (high reserve → cheaper)
    #         + fuel premium
    #         − renewable discount (solar/hydro push down price)
    #         + scarcity spike (tight reserve < 10%)
    #         + Gaussian noise

    reserve_discount = np.clip((reserve_margin - 25.0) * 2.5, -50.0, 80.0)
    renewable_mw     = solar_gen + hydro_gen
    renew_discount   = np.clip(renewable_mw / demand * 250.0, 0.0, 60.0)
    # Gas being the marginal unit pushes SMP up proportionally
    gas_share        = gas_gen / np.where(generation > 0, generation, 1.0)
    gas_push         = np.clip((gas_share - _MIX_GAS) * 400.0, -40.0, 80.0)

    smp_base = _SMP_MEAN * smp_shape * monthly_smp * day_factor

    smp = (
        smp_base
        - reserve_discount
        + fuel_pressure
        - renew_discount
        + gas_push
        + rng.normal(0, 8.0, n)
    )

    # ── Scarcity spikes (tight reserve or forced outage event) ─────────────────
    spike_mask = (reserve_margin < 10.0) | (rng.random(n) < 0.003)
    spike_mag  = rng.uniform(300.0, 1_500.0, n)
    smp        = np.where(spike_mask, np.minimum(smp + spike_mag, _SMP_CAP), smp)

    smp = np.clip(smp, _SMP_FLOOR, _SMP_CAP).round(2)
    forecast_smp = _forecast_error(rng, n, smp, vol_pct=0.05).round(2)
    forecast_smp = np.clip(forecast_smp, _SMP_FLOOR, _SMP_CAP)

    # ── Assemble DataFrame ─────────────────────────────────────────────────────
    df = pd.DataFrame({
        "timestamp":                idx,
        "smp_rm_per_mwh":           smp,
        "forecast_smp_rm_per_mwh":  forecast_smp,
        "demand_mw":                demand,
        "forecast_demand_mw":       forecast_demand,
        "available_capacity_mw":    available_cap,
        "generation_mw":            generation.round(1),
        "reserve_margin_pct":       reserve_margin,
        "coal_generation_mw":       coal_gen.round(1),
        "gas_generation_mw":        gas_gen.round(1),
        "hydro_generation_mw":      hydro_gen.round(1),
        "solar_generation_mw":      solar_gen.round(1),
        "other_generation_mw":      other_gen.round(1),
        "coal_price_index":         coal_price_idx,
        "gas_price_index":          gas_price_idx,
        "oil_price_index":          oil_price_idx,
        "is_weekend":               is_weekend,
        "is_public_holiday":        is_holiday,
        "hour":                     hours,
        "day_of_week":              dows,
        "month":                    months,
        "peak_period":              is_peak,
        "temperature_proxy":        temperature.round(2),
        "rainfall_proxy":           rainfall.round(3),
    })

    # ── Log summary statistics ─────────────────────────────────────────────────
    log.info("─── SMP (RM/MWh) ──────────────────────────────")
    log.info("  mean=%.1f  p10=%.1f  p50=%.1f  p90=%.1f  max=%.1f",
             df.smp_rm_per_mwh.mean(), df.smp_rm_per_mwh.quantile(0.10),
             df.smp_rm_per_mwh.median(), df.smp_rm_per_mwh.quantile(0.90),
             df.smp_rm_per_mwh.max())
    log.info("  spikes (>900 RM): %d periods (%.2f%%)",
             (df.smp_rm_per_mwh > 900).sum(),
             100.0 * (df.smp_rm_per_mwh > 900).mean())
    log.info("─── Demand (MW) ────────────────────────────────")
    log.info("  mean=%.0f  min=%.0f  max=%.0f",
             df.demand_mw.mean(), df.demand_mw.min(), df.demand_mw.max())
    log.info("─── Reserve margin ─────────────────────────────")
    log.info("  mean=%.1f%%  min=%.1f%%  max=%.1f%%",
             df.reserve_margin_pct.mean(), df.reserve_margin_pct.min(),
             df.reserve_margin_pct.max())
    log.info("─── Public holidays in dataset: %d periods", df.is_public_holiday.sum())

    return df


# ─── Output writers ───────────────────────────────────────────────────────────

def save_primary(df: pd.DataFrame) -> tuple[Path, Path]:
    """Write to data/raw/ (CSV) and data/curated/ (Parquet) — required outputs."""
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    CURATED_DIR.mkdir(parents=True, exist_ok=True)

    csv_path = RAW_DIR / "synthetic_energy_market_data.csv"
    pq_path  = CURATED_DIR / "energy_market_features.parquet"

    # Serialise tz-aware timestamps as ISO strings for portable CSV
    df_csv = df.copy()
    df_csv["timestamp"] = df_csv["timestamp"].dt.strftime("%Y-%m-%dT%H:%M:%S%z")
    df_csv.to_csv(csv_path, index=False, encoding="utf-8")
    log.info("CSV     → %s  (%d rows)", csv_path.relative_to(PROJECT_ROOT), len(df))

    df.to_parquet(pq_path, index=False, engine="pyarrow")
    log.info("Parquet → %s", pq_path.relative_to(PROJECT_ROOT))

    return csv_path, pq_path


def save_sample(df: pd.DataFrame, freq: str) -> None:
    """Write legacy-style files to sample-data/ for backwards compatibility."""
    SAMPLE_DIR.mkdir(parents=True, exist_ok=True)
    tag = "hh" if freq == "30min" else "hourly"
    df_csv = df.copy()
    df_csv["timestamp"] = df_csv["timestamp"].dt.strftime("%Y-%m-%dT%H:%M:%S%z")
    df_csv.to_csv(SAMPLE_DIR / f"synthetic_smp_malaysia_{tag}.csv", index=False, encoding="utf-8")
    df.to_parquet(SAMPLE_DIR / f"synthetic_smp_malaysia_{tag}.parquet", index=False, engine="pyarrow")
    log.info("Sample  → sample-data/synthetic_smp_malaysia_%s.csv", tag)


# ─── CLI ──────────────────────────────────────────────────────────────────────

def main() -> int:
    ap = argparse.ArgumentParser(
        description="Generate synthetic Peninsular Malaysia NEM half-hourly data",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
examples:
  python ml/generate_synthetic_energy_data.py
  python ml/generate_synthetic_energy_data.py --years 5 --seed 123
  python ml/generate_synthetic_energy_data.py --freq hourly
  python ml/generate_synthetic_energy_data.py --years 3 --no-sample
        """,
    )
    ap.add_argument("--years",     type=int,   default=3,
                    help="Years of history to generate (default: 3)")
    ap.add_argument("--freq",      default="30min", choices=["30min", "1h"],
                    help="Time resolution: 30min (default) or 1h")
    ap.add_argument("--seed",      type=int,   default=42)
    ap.add_argument("--no-sample", action="store_true",
                    help="Skip writing to sample-data/ (write only to data/)")

    args = ap.parse_args()

    df = generate_dataset(years=args.years, freq=args.freq, seed=args.seed)
    save_primary(df)
    if not args.no_sample:
        save_sample(df, args.freq)

    log.info("Done. Total rows: %s", f"{len(df):,}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
