"""APEX-1 Scheduler — wakes Claude on schedule for each trading session."""

import os
import sys
import logging
from pathlib import Path

from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger
import pytz
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env")

from agent import run_agent_session, get_context

# Logging
LOG_DIR = Path(__file__).parent / "logs"
LOG_DIR.mkdir(exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
    handlers=[
        logging.FileHandler(LOG_DIR / "apex.log"),
        logging.StreamHandler(sys.stdout),
    ],
)
logger = logging.getLogger("apex.scheduler")

ET = pytz.timezone("America/New_York")
scheduler = BlockingScheduler(timezone=ET)


def job(session_type):
    """Run a trading session. Catches all exceptions to prevent scheduler crash."""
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
