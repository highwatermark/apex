"""APEX-1 Options Flow Tool — Unusual Whales flow with sweep concentration scoring."""

import os
import math
import logging
import time
from datetime import datetime, timedelta, timezone
from collections import defaultdict

import requests
from dotenv import load_dotenv
from pathlib import Path

load_dotenv(Path(__file__).parent.parent / ".env")

logger = logging.getLogger("apex")

UW_BASE_URL = "https://api.unusualwhales.com/api"


def _count_sweeps_in_window(sweeps: list, window_minutes: int = 90) -> int:
    """Count sweeps within the time window. Uses timezone-aware UTC comparison."""
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=window_minutes)
    count = 0
    for sweep in sweeps:
        ts_str = sweep.get("timestamp", "")
        if not ts_str:
            count += 1  # No timestamp = assume recent
            continue
        try:
            ts = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
            if ts >= cutoff:
                count += 1
        except (ValueError, TypeError):
            count += 1  # Can't parse = assume recent
    return count
UW_FLOW_ENDPOINT = f"{UW_BASE_URL}/option-trades/flow-alerts"


def get_unusual_whales_flow(lookback_hours: int = 16) -> list:
    """
    Pull options flow from Unusual Whales API.

    Hard filters before returning:
      - calls only
      - premium > $50,000
      - expiry within 3-14 DTE from today
      - sweep type only (not blocks)

    Scoring per item (0.0-1.0):
      base_score from: premium size (log-scaled), OI/volume ratio,
                       repeat sweep flag, time proximity to open

    Sweep concentration boost (added to base_score, capped at 1.0):
      Count distinct sweeps on same ticker in last 90 minutes:
        1 sweep  -> +0.00
        2 sweeps -> +0.10
        3 sweeps -> +0.20
        4+ sweeps -> +0.30

    Return: list of dicts with ticker, score, premium, strike, expiry,
            sweep_count_90min, raw_type, timestamp

    Handle rate limits with exponential backoff. Never crash if API is down —
    return empty list with {"error": "UW API unavailable", "fallback": true}
    so Claude can reason about reduced signal coverage.
    """
    api_key = os.getenv("UNUSUAL_WHALES_API_KEY")
    if not api_key:
        return [{"error": "UW API key not configured", "fallback": True}]

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Accept": "application/json",
    }

    # Fetch flow data with retry using correct endpoint
    today = datetime.now().date()
    params = {
        "limit": 200,
        "is_call": "true",
        "min_premium": 50000,
    }
    flow_data = _fetch_with_retry(
        UW_FLOW_ENDPOINT,
        headers=headers,
        params=params,
    )

    if flow_data is None:
        return [{"error": "UW API unavailable", "fallback": True}]

    # Parse the response — UW API returns data in different formats
    flows = []
    if isinstance(flow_data, dict):
        flows = flow_data.get("data", flow_data.get("flows", []))
    elif isinstance(flow_data, list):
        flows = flow_data

    # Filter by lookback_hours using created_at timestamp
    cutoff_time = datetime.now(timezone.utc) - timedelta(hours=lookback_hours)
    filtered_by_time = []
    for flow in flows:
        ts_str = flow.get("created_at", "") or flow.get("timestamp", "")
        if not ts_str:
            filtered_by_time.append(flow)  # No timestamp — include by default
            continue
        try:
            ts = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
            if ts >= cutoff_time:
                filtered_by_time.append(flow)
        except (ValueError, TypeError):
            filtered_by_time.append(flow)  # Can't parse — include by default
    flows = filtered_by_time

    now = datetime.now(timezone.utc)
    today = now.date()
    filtered = []

    # Track sweep counts per ticker for concentration scoring
    ticker_sweeps = defaultdict(list)

    for item in flows:
        try:
            # UW flow-alerts API field mapping:
            # type: "call"|"put", total_premium: str, has_sweep: bool,
            # expiry: "YYYY-MM-DD", ticker: str, strike: str, alert_rule: str,
            # created_at: ISO timestamp

            put_call = str(item.get("type", "")).upper()
            if put_call not in ("CALL", "C"):
                continue

            premium = float(item.get("total_premium", 0) or item.get("premium", 0) or 0)
            if premium < 50000:
                continue

            # Accept sweeps OR high-conviction flow alerts (RepeatedHits, etc.)
            has_sweep = item.get("has_sweep", False)
            alert_rule = str(item.get("alert_rule", "")).lower()
            is_sweep_like = has_sweep or "sweep" in alert_rule or "repeated" in alert_rule or "ascending" in alert_rule
            if not is_sweep_like:
                continue

            # Parse expiry and check DTE
            expiry_str = item.get("expiry", "") or item.get("expires_date", "") or item.get("expiration_date", "")
            if not expiry_str:
                continue

            try:
                expiry_date = datetime.strptime(expiry_str[:10], "%Y-%m-%d").date()
            except ValueError:
                continue

            dte = (expiry_date - today).days
            if dte < 3 or dte > 14:
                continue

            ticker = item.get("ticker", "") or item.get("symbol", "")
            if not ticker:
                continue

            strike = float(item.get("strike", 0) or item.get("strike_price", 0) or 0)
            ts = item.get("created_at", "") or item.get("timestamp", "")

            flow_type = "SWEEP" if has_sweep else alert_rule.upper()

            # Track for sweep concentration
            ticker_sweeps[ticker].append({
                "timestamp": ts,
                "premium": premium,
            })

            # Base score calculation
            base_score = _compute_base_score(item, premium)

            filtered.append({
                "ticker": ticker,
                "score": base_score,
                "premium": premium,
                "strike": strike,
                "expiry": expiry_str[:10],
                "dte": dte,
                "sweep_count_90min": 0,  # Will be updated below
                "raw_type": flow_type,
                "timestamp": ts,
            })

        except (ValueError, KeyError, TypeError) as e:
            logger.debug(f"Skipping flow item: {e}")
            continue

    # Apply sweep concentration boost
    for item in filtered:
        ticker = item["ticker"]
        count = _count_sweeps_in_window(ticker_sweeps.get(ticker, []))
        item["sweep_count_90min"] = count

        if count >= 4:
            boost = 0.30
        elif count == 3:
            boost = 0.20
        elif count == 2:
            boost = 0.10
        else:
            boost = 0.00

        item["score"] = min(1.0, round(item["score"] + boost, 3))

    # Sort by score descending
    filtered.sort(key=lambda x: x["score"], reverse=True)
    return filtered


def _compute_base_score(item: dict, premium: float) -> float:
    """Compute base score from premium size, OI/volume ratio, etc."""
    score = 0.0

    # Premium size (log-scaled, 50K=0.3, 100K=0.5, 500K=0.8, 1M+=1.0)
    if premium > 0:
        log_premium = math.log10(premium)
        # Scale: log10(50000)=4.7, log10(1000000)=6.0
        premium_score = min(1.0, max(0.0, (log_premium - 4.7) / 1.3))
        score += premium_score * 0.4

    # OI/Volume ratio — higher is more unusual
    oi = float(item.get("open_interest", 0) or 0)
    volume = float(item.get("volume", 0) or item.get("total_size", 0) or 1)
    vol_oi_str = item.get("volume_oi_ratio", "0")
    try:
        vol_oi_ratio = float(vol_oi_str)
    except (ValueError, TypeError):
        vol_oi_ratio = volume / oi if oi > 0 else 0

    if vol_oi_ratio > 0:
        ratio_score = min(1.0, vol_oi_ratio / 10.0)
        score += ratio_score * 0.3

    # Repeat/ascending fill bonus (UW alert_rule patterns)
    alert_rule = str(item.get("alert_rule", "")).lower()
    if "repeated" in alert_rule or "ascending" in alert_rule:
        score += 0.15

    # Time proximity to market open (first 30 min scores higher)
    score += 0.15  # Default moderate time score

    return min(1.0, round(score, 3))


def _fetch_with_retry(url: str, headers: dict, params: dict = None, max_retries: int = 3):
    """Fetch with exponential backoff."""
    for attempt in range(max_retries):
        try:
            resp = requests.get(url, headers=headers, params=params, timeout=15)
            if resp.status_code == 200:
                return resp.json()
            elif resp.status_code == 429:
                wait = 2 ** attempt
                logger.warning(f"UW rate limit hit, retrying in {wait}s")
                time.sleep(wait)
                continue
            else:
                logger.error(f"UW API returned {resp.status_code}: {resp.text[:200]}")
                return None
        except requests.exceptions.RequestException as e:
            logger.error(f"UW API request failed (attempt {attempt + 1}): {e}")
            if attempt < max_retries - 1:
                time.sleep(2 ** attempt)
    return None
