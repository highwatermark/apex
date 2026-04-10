"""Test ML signal scorer — scoring logic, confidence mapping, output format."""
import json
from datetime import date, timedelta


def test_score_sweep_with_high_premium():
    """A sweep with $500K+ premium should score high."""
    from tools.signal_scorer import score_signal
    signal = {
        "option_type": "CALL",
        "order_type": "sweep open",
        "vol_oi_ratio": 3.5,
        "premium": 600_000,
        "directional_pct": 0.92,
        "directional_side": "ASK",
        "has_singleleg": True,
        "has_multileg": False,
        "trade_count": 5,
        "iv_rank": 40,
        "dte": 7,
        "next_earnings_date": "",
        "ticker": "AAPL",
    }
    score, breakdown = score_signal(signal)
    # sweep(+2) + opening(+2) + vol_oi_tier1+2(+2) + premium_tier2(+4) + direction_tier2(+2) + singleleg(+1) + block(+1) - dte<14(-1) = 13
    assert score >= 10, f"High-quality sweep should score >= 10, got {score}: {breakdown}"


def test_score_regular_low_premium():
    """A regular order with low premium and poor metrics should score low."""
    from tools.signal_scorer import score_signal
    signal = {
        "option_type": "CALL",
        "order_type": "regular",
        "vol_oi_ratio": 0.5,
        "premium": 60_000,
        "directional_pct": 0.60,
        "directional_side": "ASK",
        "has_singleleg": False,
        "has_multileg": True,
        "trade_count": 50,
        "iv_rank": 80,
        "dte": 4,
        "next_earnings_date": "",
        "ticker": "AAPL",
    }
    score, breakdown = score_signal(signal)
    # No sweep, no opening, no vol/OI tier, no premium tier, no direction tier, no singleleg, no block
    # iv_rank>70(-3), dte<6(-2) = -5
    assert score < MIN_SCORE, f"Low-quality signal should score < {MIN_SCORE}, got {score}: {breakdown}"


def test_score_excludes_puts():
    """PUT options should get score 0."""
    from tools.signal_scorer import score_signal
    signal = {"option_type": "PUT", "order_type": "sweep", "premium": 500_000}
    score, breakdown = score_signal(signal)
    assert score == 0


def test_score_excluded_ticker():
    """Excluded tickers (TSLA, etc) should score very negative."""
    from tools.signal_scorer import score_signal
    signal = {
        "option_type": "CALL",
        "order_type": "sweep",
        "vol_oi_ratio": 3.5,
        "premium": 600_000,
        "directional_pct": 0.95,
        "has_singleleg": True,
        "has_multileg": False,
        "trade_count": 5,
        "iv_rank": 40,
        "dte": 7,
        "next_earnings_date": "",
        "ticker": "TSLA",
    }
    score, breakdown = score_signal(signal)
    assert score < 0, f"TSLA should score negative due to -100 ticker weight, got {score}"


def test_confidence_mapping():
    """Score-to-confidence mapping should be in expected range."""
    from tools.signal_scorer import score_to_confidence
    assert score_to_confidence(0) == 0.0
    assert score_to_confidence(6) == 0.6
    assert 0.75 <= score_to_confidence(10) <= 0.90
    assert score_to_confidence(15) == 1.0
    assert score_to_confidence(20) == 1.0  # Capped at 1.0


def test_parse_flow_alert_valid():
    """A well-formed UW flow alert should parse correctly."""
    from tools.signal_scorer import _parse_flow_alert
    from datetime import datetime, timedelta
    # Use a date 10 days out so DTE filter passes
    future = (datetime.now() + timedelta(days=10)).strftime("%y%m%d")
    alert = {
        "ticker": "AAPL",
        "option_chain": f"AAPL{future}C00200000",
        "total_premium": "350000",
        "volume": 500,
        "open_interest": 1000,
        "volume_oi_ratio": "0.5",
        "has_sweep": True,
        "has_floor": False,
        "all_opening_trades": True,
        "total_ask_side_prem": "300000",
        "total_bid_side_prem": "50000",
        "has_singleleg": True,
        "has_multileg": False,
        "trade_count": 8,
        "created_at": "2026-03-23T10:00:00Z",
        "underlying_price": "205.50",
        "bid": "3.50",
        "ask": "4.00",
    }
    result = _parse_flow_alert(alert)
    assert result is not None
    assert result["ticker"] == "AAPL"
    assert result["premium"] == 350000
    assert result["option_type"] == "CALL"
    assert "sweep" in result["order_type"]
    assert "open" in result["order_type"]
    assert result["directional_pct"] > 0.8  # 300K / 350K = 85%+


def test_parse_flow_alert_excluded_ticker():
    """Excluded tickers should return None."""
    from tools.signal_scorer import _parse_flow_alert
    alert = {"ticker": "SPY", "option_chain": "SPY260330C00650000", "total_premium": "500000"}
    assert _parse_flow_alert(alert) is None


def test_parse_flow_alert_short_dte_filtered():
    """Signals with DTE < 3 should be filtered out."""
    from tools.signal_scorer import _parse_flow_alert
    tomorrow = (date.today() + timedelta(days=1)).strftime("%y%m%d")
    alert = {
        "ticker": "AAPL",
        "option_chain": f"AAPL{tomorrow}C00200000",
        "total_premium": "350000",
        "volume": 500,
        "open_interest": 1000,
    }
    assert _parse_flow_alert(alert) is None


def test_generate_signals_writes_output(tmp_path):
    """generate_signals should write a valid JSON file."""
    from unittest.mock import patch
    from tools.signal_scorer import generate_signals, OUTPUT_PATH
    import tools.signal_scorer as scorer

    # Mock the UW fetch to return test data
    expiry = (date.today() + timedelta(days=7)).isoformat()
    mock_signals = [{
        "ticker": "AAPL",
        "option_type": "CALL",
        "order_type": "sweep open",
        "vol_oi_ratio": 3.5,
        "premium": 600_000,
        "directional_pct": 0.92,
        "directional_side": "ASK",
        "has_singleleg": True,
        "has_multileg": False,
        "trade_count": 5,
        "iv_rank": 40,
        "dte": 7,
        "next_earnings_date": "",
        "strike": 200.0,
        "expiration": expiry,
        "underlying_price": 205.0,
        "created_at": "2026-03-23T10:00:00Z",
        "signal_id": "test123",
        "volume": 500,
        "open_interest": 1000,
        "accepted": False,
        "score": 0,
        "bid": 3.50,
        "ask": 4.00,
    }]

    original_path = scorer.OUTPUT_PATH
    scorer.OUTPUT_PATH = tmp_path / "ml_signals.json"

    with patch("tools.signal_scorer.fetch_live_flow", return_value=mock_signals):
        result = generate_signals()

    scorer.OUTPUT_PATH = original_path

    assert result["status"] == "ok"
    assert result["signals_accepted"] >= 1

    output = json.loads((tmp_path / "ml_signals.json").read_text())
    assert "signals" in output
    assert len(output["signals"]) >= 1
    sig = output["signals"][0]
    assert sig["ticker"] == "AAPL"
    assert sig["confidence"] >= 0.6
    assert sig["direction"] == "call"
    assert "timestamp" in sig


# Import MIN_SCORE for use in tests
from tools.signal_scorer import MIN_SCORE
