"""APEX-1 configuration — loads environment variables and defines constants."""

import os
from pathlib import Path
from dotenv import load_dotenv

# Load .env from project root
load_dotenv(Path(__file__).parent / ".env")

# Alpaca
ALPACA_API_KEY = os.getenv("ALPACA_API_KEY")
ALPACA_SECRET_KEY = os.getenv("ALPACA_SECRET_KEY")
ALPACA_BASE_URL = os.getenv("ALPACA_BASE_URL", "https://paper-api.alpaca.markets")

# Anthropic
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY")

# Telegram
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")

# Unusual Whales
UNUSUAL_WHALES_API_KEY = os.getenv("UNUSUAL_WHALES_API_KEY")

# Safety
LIVE_TRADING_ENABLED = os.getenv("LIVE_TRADING_ENABLED", "false").lower() == "true"

# Paths
PROJECT_ROOT = Path(__file__).parent
STATE_DIR = PROJECT_ROOT / "state"
DB_DIR = PROJECT_ROOT / "db"
LOGS_DIR = PROJECT_ROOT / "logs"
PROMPTS_DIR = PROJECT_ROOT / "prompts"

# Trading safety limits (hardcoded, never overridden by Claude)
MAX_LIVE_POSITION_USD = 40.00
MAX_PAPER_POSITION_USD = 160.00
MIN_DTE = 3
ALLOWED_DIRECTIONS = ["call"]
MAX_OPEN_POSITIONS = 3
DAILY_DRAWDOWN_LIMIT_PCT = 0.08
WEEKLY_DRAWDOWN_LIMIT_PCT = 0.20
TARGET_GAIN_PCT = 0.80
STOP_LOSS_PCT = -0.40
