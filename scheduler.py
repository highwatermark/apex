"""APEX-1 Scheduler — wakes Claude on schedule for each trading session."""

import os
import sys
import logging
from pathlib import Path
from datetime import datetime
from logging.handlers import RotatingFileHandler

from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger
import pytz
from dotenv import load_dotenv

US_MARKET_HOLIDAYS_2026 = {
    "2026-01-01", "2026-01-19", "2026-02-16", "2026-04-03",
    "2026-05-25", "2026-07-03", "2026-09-07", "2026-11-26", "2026-12-25",
}


def _is_trading_day() -> bool:
    """Check if today is a trading day. Uses static holiday list + weekday check."""
    today = datetime.now().strftime("%Y-%m-%d")
    if today in US_MARKET_HOLIDAYS_2026:
        return False
    day_of_week = datetime.now().weekday()
    if day_of_week >= 5:
        return False
    # Try Alpaca calendar as additional check
    try:
        from tools.alpaca import _get_client
        client = _get_client(is_paper=True)
        calendar = client.get_calendar(start=today, end=today)
        return len(calendar) > 0
    except Exception:
        return True  # Static check already passed; weekday + not a known holiday

load_dotenv(Path(__file__).parent / ".env")

from agent import run_agent_session, get_context

# Logging
LOG_DIR = Path(__file__).parent / "logs"
LOG_DIR.mkdir(exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
    handlers=[
        RotatingFileHandler(LOG_DIR / "apex.log", maxBytes=10*1024*1024, backupCount=5),
        logging.StreamHandler(sys.stdout),
    ],
)
logger = logging.getLogger("apex.scheduler")

ET = pytz.timezone("America/New_York")
scheduler = BlockingScheduler(timezone=ET)


def _has_open_positions() -> bool:
    """Quick check for open positions via Alpaca — no Claude API call needed."""
    try:
        from tools.alpaca import get_positions
        positions = get_positions(is_paper=True)
        paper_count = len([p for p in positions if isinstance(p, dict) and "error" not in p])
        live_count = 0
        if os.getenv("LIVE_TRADING_ENABLED", "false").lower() == "true":
            live_positions = get_positions(is_paper=False)
            live_count = len([p for p in live_positions if isinstance(p, dict) and "error" not in p])
        total = paper_count + live_count
        return total > 0
    except Exception as e:
        logger.warning(f"Position check failed ({e}), running monitor as precaution")
        return True  # Fail-open: if we can't check, run the monitor


def job(session_type):
    """Run a trading session. Catches all exceptions to prevent scheduler crash."""
    if not _is_trading_day():
        logger.info(f"Not a trading day — skipping {session_type}")
        return

    # Smart monitor gate: skip Claude API call when no positions to monitor
    if session_type == "monitor":
        has_positions = _has_open_positions()
        if not has_positions:
            logger.info("Monitor skipped — no open positions")
            return

    try:
        logger.info(f"Scheduler firing: {session_type}")
        run_agent_session(session_type, get_context(session_type))
    except Exception as e:
        logger.error(f"Session {session_type} crashed: {e}", exc_info=True)
        try:
            from tools.telegram import send_telegram
            send_telegram(f"APEX-1 ERROR: {session_type} session crashed: {str(e)[:200]}")
        except Exception:
            pass


# GEX + Momentum Signal Generation — 8:15am ET (before premarket brief)
def generate_signals_job():
    """Run the GEX + momentum signal engine to produce candidates before premarket."""
    if not _is_trading_day():
        logger.info("Not a trading day — skipping signal generation")
        return
    try:
        from tools.signal import generate_signals
        logger.info("Scheduler firing: signal_generation")
        result = generate_signals()
        logger.info(f"Signal generation complete: {result.get('signals_accepted', 0)} candidates")
        if result.get("signals_accepted", 0) > 0:
            from tools.telegram import send_telegram
            top = result.get("top_signals", [])[:3]
            top_str = ", ".join(f"{s['ticker']}({s['setup']} {s['confidence']})" for s in top)
            send_telegram(f"APEX-1 Signals: {result['signals_accepted']} GEX candidates. Top: {top_str}")
    except Exception as e:
        logger.error(f"Signal generation crashed: {e}", exc_info=True)

scheduler.add_job(
    generate_signals_job,
    CronTrigger(hour=8, minute=15, day_of_week="mon-fri", timezone=ET),
    id="signal_generation",
    name="GEX Signal Generation (8:15am)",
)

# Pre-market brief — 8:30am ET
scheduler.add_job(
    lambda: job("premarket"),
    CronTrigger(hour=8, minute=30, day_of_week="mon-fri", timezone=ET),
    id="premarket",
    name="Pre-Market Brief",
)

# Primary trading window — 9:45am ET
scheduler.add_job(
    lambda: job("trading"),
    CronTrigger(hour=9, minute=45, day_of_week="mon-fri", timezone=ET),
    id="trading_am",
    name="AM Trading Window",
)

# Position monitor — every 5 minutes during trading hours
scheduler.add_job(
    lambda: job("monitor"),
    CronTrigger(
        minute="*/5",
        hour="10,11,12,13,14,15",
        day_of_week="mon-fri",
        timezone=ET,
    ),
    id="monitor",
    name="Position Monitor (5min)",
)

# Secondary trading window — 2:00pm ET
scheduler.add_job(
    lambda: job("trading"),
    CronTrigger(hour=14, minute=0, day_of_week="mon-fri", timezone=ET),
    id="trading_pm",
    name="PM Trading Window",
)

# Hard close — 3:45pm ET, no exceptions
scheduler.add_job(
    lambda: job("force_close"),
    CronTrigger(hour=15, minute=45, day_of_week="mon-fri", timezone=ET),
    id="force_close",
    name="Force Close (3:45pm)",
)

# Post-market reflection — 4:30pm ET
scheduler.add_job(
    lambda: job("postmarket"),
    CronTrigger(hour=16, minute=30, day_of_week="mon-fri", timezone=ET),
    id="postmarket",
    name="Post-Market Reflection",
)

# Evolution — 5:00pm ET (agent checks if it's due every 5 trading days)
scheduler.add_job(
    lambda: job("evolution"),
    CronTrigger(hour=17, minute=0, day_of_week="mon-fri", timezone=ET),
    id="evolution",
    name="Strategy Evolution",
)


if __name__ == "__main__":
    # Initialize database
    from db.schema import init_db
    init_db()

    # Startup notification
    try:
        from tools.telegram import send_telegram
        from tools.memory import read_state
        state = read_state()
        live_mode = os.getenv("LIVE_TRADING_ENABLED", "false").upper()
        send_telegram(
            f"APEX-1 online. Day {state.get('day_number', 0)}. "
            f"Live trading: {live_mode}. "
            f"Waiting for 8:30am ET."
        )
    except Exception as e:
        logger.error(f"Startup notification failed: {e}")

    logger.info("APEX-1 Scheduler started. All sessions registered.")
    logger.info("Sessions: premarket(8:30), trading(9:45,14:00), monitor(5min), force_close(15:45), postmarket(16:30), evolution(17:00)")

    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        logger.info("Scheduler stopped.")
