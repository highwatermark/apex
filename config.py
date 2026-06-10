"""APEX-1 configuration — loads environment variables and defines constants.

Data backbone: Alpaca only (broker + market data). Reasoning: Anthropic.
Audit/notifications: Telegram. No external signal vendors.
"""

import os
from pathlib import Path
from dotenv import load_dotenv

# Load .env from project root
load_dotenv(Path(__file__).parent / ".env")

# Alpaca — broker execution AND all market data (stocks, options, contracts/OI)
ALPACA_API_KEY = os.getenv("ALPACA_API_KEY")
ALPACA_SECRET_KEY = os.getenv("ALPACA_SECRET_KEY")
ALPACA_BASE_URL = os.getenv("ALPACA_BASE_URL", "https://paper-api.alpaca.markets")

# Anthropic — the agent's reasoning brain
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY")

# Telegram — audit log / notifications only (not an approval gate)
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")

# Safety
LIVE_TRADING_ENABLED = os.getenv("LIVE_TRADING_ENABLED", "false").lower() == "true"

# Paths
PROJECT_ROOT = Path(__file__).parent
STATE_DIR = PROJECT_ROOT / "state"
DB_DIR = PROJECT_ROOT / "db"
LOGS_DIR = PROJECT_ROOT / "logs"
PROMPTS_DIR = PROJECT_ROOT / "prompts"

# ── Trading safety limits (hardcoded, never overridden by Claude) ──────────────
MAX_LIVE_POSITION_USD = 40.00
MAX_PAPER_POSITION_USD = 160.00
MIN_DTE = 3
ALLOWED_DIRECTIONS = ["call"]
MAX_OPEN_POSITIONS = 3
DAILY_DRAWDOWN_LIMIT_PCT = 0.08
WEEKLY_DRAWDOWN_LIMIT_PCT = 0.20
TARGET_GAIN_PCT = 0.80
STOP_LOSS_PCT = -0.40

# ── Compounding-aware position sizing ─────────────────────────────────────────
# Risk a fixed fraction of CURRENT equity per trade so size scales with the
# account. Dollar risk is (RISK_FRACTION x equity); contracts are derived from
# that risk and the -40% stop distance. The MAX_*_POSITION_USD ceilings above
# still bind as a non-overridable backstop — on a large paper account the ceiling
# will dominate until it is deliberately raised after the validation gate.
RISK_FRACTION = 0.01            # 1% of equity at risk per trade
MIN_CONTRACTS = 1
MAX_CONTRACTS = 10              # hard cap regardless of equity

# ── Signal universe (GEX + momentum) ──────────────────────────────────────────
# Liquid index ETFs: deep, tight-spread, meaningful dealer gamma, and NO earnings
# (which removes the earnings-data dependency for the core book). Single names can
# be added later with earnings handled via Alpaca corporate actions.
GEX_UNIVERSE = ["SPY", "QQQ", "IWM"]

# Number of near-dated days of expiries to include when building the gamma map.
GEX_EXPIRY_WINDOW_DAYS = 14

# Dealer-gamma sign convention. Standard simplified model: dealers are long call
# gamma and short put gamma, so net GEX = sum(call gamma$) - sum(put gamma$).
# Positive net GEX => dealers dampen moves (price pins / mean-reverts).
# Negative net GEX => dealers amplify moves (price trends / breaks out).
DEALER_CALL_SIGN = +1
DEALER_PUT_SIGN = -1

# Risk-free rate used in Black-Scholes greeks / IV solves.
RISK_FREE_RATE = 0.05

# ── Volatility regime gauge (VIX replacement) ─────────────────────────────────
# Alpaca exposes no VIX index, so the regime gauge is SPY ATM implied volatility
# solved locally from the option chain. We target a ~30-day tenor to match VIX's
# 30-day constant-maturity definition (the dominant calibration gap vs. a short-
# dated read). The number is skew-free ATM IV, so it sits slightly BELOW true VIX;
# thresholds below are set a touch lower to compensate and are deliberately tunable
# from paper-trading data — do not treat them as hard VIX values.
REGIME_TARGET_DTE = 30          # tenor for the ATM-IV vol gauge, matches VIX
REGIME_VOL_RISKOFF = 26.0       # gauge (VIX-like points) above this => RISK_OFF
REGIME_VOL_NEUTRAL = 17.0       # gauge at/above this (or SPY < SMA20) => NEUTRAL
