"""APEX-1 Gamma Exposure (GEX) — dealer-positioning map computed from Alpaca data.

This is APEX-1's primary structural signal. Unlike options *flow* (which reports
trades after they print), the gamma map describes where market makers are
mechanically forced to hedge, i.e. where price is likely to pin, accelerate, or
stall *before* it moves.

Everything here is computed from data APEX-1 already has:
  - per-strike open interest + EOD close  → Alpaca contracts endpoint
  - underlying spot                        → Alpaca latest trade
  - gamma + implied volatility             → tools.blackscholes (local)

No external vendor. Note the open-interest figure Alpaca reports is T+1 (prior
session close), so the map reflects positioning as of the last close — acceptable
for a session-open structural read, and documented as such.
"""

import logging
from datetime import date, datetime, timedelta

from alpaca.trading.requests import GetOptionContractsRequest

from config import (
    GEX_EXPIRY_WINDOW_DAYS,
    DEALER_CALL_SIGN,
    DEALER_PUT_SIGN,
    RISK_FREE_RATE,
)
from tools.alpaca import _get_client, get_spot_price, _extract_direction
from tools.blackscholes import call_gamma, implied_vol_call

logger = logging.getLogger("apex")

# Only strikes within this band of spot carry meaningful gamma; far wings are noise.
_STRIKE_BAND = 0.15


def _fetch_contracts(ticker: str, window_days: int) -> list:
    """Fetch all near-dated option contracts (calls + puts) for a ticker.

    Returns the raw Alpaca contract objects across pages. Empty list on failure.
    """
    today = date.today()
    client = _get_client(is_paper=True)
    req = GetOptionContractsRequest(
        underlying_symbols=[ticker],
        expiration_date_gte=today.isoformat(),
        expiration_date_lte=(today + timedelta(days=window_days)).isoformat(),
        limit=10000,
    )
    contracts = []
    try:
        page_token = None
        for _ in range(10):  # safety bound on pagination
            if page_token:
                req.page_token = page_token
            resp = client.get_option_contracts(req)
            batch = resp.option_contracts if hasattr(resp, "option_contracts") else []
            contracts.extend(batch)
            page_token = getattr(resp, "next_page_token", None)
            if not page_token:
                break
    except Exception as e:
        logger.error(f"GEX contract fetch failed for {ticker}: {e}")
        return contracts
    return contracts


def _build_legs(contracts: list, spot: float) -> list:
    """Reduce raw contracts to gamma legs: {type, strike, oi, iv, T}.

    Filters to strikes near spot with positive OI and a solvable IV.
    """
    legs = []
    lo, hi = spot * (1 - _STRIKE_BAND), spot * (1 + _STRIKE_BAND)
    for c in contracts:
        try:
            strike = float(c.strike_price) if c.strike_price else 0.0
            if strike <= 0 or strike < lo or strike > hi:
                continue
            oi = int(float(c.open_interest)) if c.open_interest is not None else 0
            if oi <= 0:
                continue
            close_price = float(c.close_price) if c.close_price is not None else 0.0
            if close_price <= 0:
                continue
            exp = c.expiration_date
            dte = (exp - date.today()).days
            T = max(dte, 0) / 365.0
            if T <= 0:
                continue
            # Direction from the contract, with OCC-symbol fallback
            ctype = str(getattr(c, "type", "")).lower()
            if "call" not in ctype and "put" not in ctype:
                ctype = _extract_direction(str(c.symbol))
            is_call = "call" in ctype
            # IV: calls solved directly; puts solved via call price using put-call parity
            if is_call:
                iv = implied_vol_call(close_price, spot, strike, T, RISK_FREE_RATE)
            else:
                call_equiv = close_price + spot - strike * (1 - RISK_FREE_RATE * T)
                iv = implied_vol_call(max(call_equiv, 0.01), spot, strike, T, RISK_FREE_RATE)
            if iv <= 0:
                continue
            legs.append({
                "type": "call" if is_call else "put",
                "strike": strike,
                "oi": oi,
                "iv": iv,
                "T": T,
            })
        except Exception:
            continue
    return legs


def _net_gamma_at(legs: list, S: float) -> float:
    """Signed dealer dollar-gamma across all legs at a hypothetical spot S.

    Per-leg dollar gamma per 1% move = gamma * OI * 100 * S^2 * 0.01.
    Calls and puts are signed by the dealer convention in config.
    """
    total = 0.0
    for leg in legs:
        g = call_gamma(S, leg["strike"], leg["T"], leg["iv"], RISK_FREE_RATE)
        dollar_gamma = g * leg["oi"] * 100 * (S ** 2) * 0.01
        sign = DEALER_CALL_SIGN if leg["type"] == "call" else DEALER_PUT_SIGN
        total += sign * dollar_gamma
    return total


def _zero_gamma_flip(legs: list, spot: float) -> float:
    """Scan a price grid around spot for the zero-gamma flip (sign change in net GEX).

    Returns the interpolated crossing price, or None if no crossing in the band.
    """
    steps = 41
    lo, hi = spot * (1 - _STRIKE_BAND), spot * (1 + _STRIKE_BAND)
    grid = [lo + (hi - lo) * i / (steps - 1) for i in range(steps)]
    prev_p, prev_v = None, None
    for p in grid:
        v = _net_gamma_at(legs, p)
        if prev_v is not None and prev_v != v and (prev_v <= 0 <= v or prev_v >= 0 >= v):
            # linear interpolation between the two grid points
            frac = abs(prev_v) / (abs(prev_v) + abs(v)) if (abs(prev_v) + abs(v)) > 0 else 0.5
            return round(prev_p + (p - prev_p) * frac, 2)
        prev_p, prev_v = p, v
    return None


def compute_gex(ticker: str) -> dict:
    """
    Build the dealer-gamma map for one underlying.

    Returns:
      {
        ticker, spot, net_gex, gamma_regime ('positive'|'negative'),
        zero_gamma_flip, call_wall, put_wall,
        total_call_gamma, total_put_gamma, n_legs, oi_date, note
      }
    'positive' gamma => dealers dampen moves (price pins / mean-reverts).
    'negative' gamma => dealers amplify moves (price trends / breaks out).
    On failure returns {error, ticker}.
    """
    spot = get_spot_price(ticker)
    if spot <= 0:
        return {"error": f"No spot price for {ticker}", "ticker": ticker}

    contracts = _fetch_contracts(ticker, GEX_EXPIRY_WINDOW_DAYS)
    if not contracts:
        return {"error": f"No contracts for {ticker}", "ticker": ticker}

    legs = _build_legs(contracts, spot)
    if not legs:
        return {"error": f"No usable gamma legs for {ticker}", "ticker": ticker, "spot": spot}

    # Per-strike dollar gamma at current spot, split by side, for the walls
    call_by_strike, put_by_strike = {}, {}
    total_call_gamma = total_put_gamma = 0.0
    for leg in legs:
        g = call_gamma(spot, leg["strike"], leg["T"], leg["iv"], RISK_FREE_RATE)
        dollar_gamma = g * leg["oi"] * 100 * (spot ** 2) * 0.01
        if leg["type"] == "call":
            call_by_strike[leg["strike"]] = call_by_strike.get(leg["strike"], 0.0) + dollar_gamma
            total_call_gamma += dollar_gamma
        else:
            put_by_strike[leg["strike"]] = put_by_strike.get(leg["strike"], 0.0) + dollar_gamma
            total_put_gamma += dollar_gamma

    net_gex = DEALER_CALL_SIGN * total_call_gamma + DEALER_PUT_SIGN * total_put_gamma
    call_wall = max(call_by_strike, key=call_by_strike.get) if call_by_strike else None
    put_wall = max(put_by_strike, key=put_by_strike.get) if put_by_strike else None
    flip = _zero_gamma_flip(legs, spot)

    oi_date = None
    try:
        raw_oi_date = getattr(contracts[0], "open_interest_date", None)
        oi_date = raw_oi_date.isoformat() if hasattr(raw_oi_date, "isoformat") else (str(raw_oi_date) if raw_oi_date else None)
    except Exception:
        pass

    return {
        "ticker": ticker,
        "spot": round(spot, 2),
        "net_gex": round(net_gex, 0),
        "gamma_regime": "positive" if net_gex > 0 else "negative",
        "zero_gamma_flip": flip,
        "call_wall": call_wall,
        "put_wall": put_wall,
        "total_call_gamma": round(total_call_gamma, 0),
        "total_put_gamma": round(total_put_gamma, 0),
        "n_legs": len(legs),
        "oi_date": oi_date,
        "note": ("Net GEX positive: dealers suppress volatility — expect mean-reversion / pinning toward walls."
                 if net_gex > 0 else
                 "Net GEX negative: dealers amplify volatility — expect trending / breakout behavior."),
    }


if __name__ == "__main__":
    import json
    logging.basicConfig(level=logging.INFO)
    for t in ["SPY", "QQQ", "IWM"]:
        print(json.dumps(compute_gex(t), indent=2, default=str))
