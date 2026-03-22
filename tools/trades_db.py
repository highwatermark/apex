"""APEX-1 Trade History Query Tool — episodic memory access."""
import sqlite3
import logging
from pathlib import Path
from datetime import datetime

logger = logging.getLogger("apex")
DB_PATH = Path(__file__).parent.parent / "db" / "trades.db"


def query_trades(date: str = None, limit: int = 50) -> list:
    """
    Query trade history from the episodic memory database.
    Default: returns today's trades. Pass a date (YYYY-MM-DD) for a specific day.
    Use this in postmarket to review what happened, and in evolution to analyze patterns.
    """
    if date is None:
        date = datetime.now().strftime("%Y-%m-%d")
    try:
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute(
            "SELECT * FROM trades WHERE date = ? ORDER BY id DESC LIMIT ?",
            (date, limit)
        )
        rows = [dict(row) for row in cursor.fetchall()]
        conn.close()
        return rows
    except Exception as e:
        logger.error(f"query_trades error: {e}")
        return [{"error": str(e)}]


def query_trades_range(start_date: str, end_date: str, limit: int = 200) -> list:
    """
    Query trades over a date range. Used in evolution cycles to analyze 5-day performance.
    """
    try:
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute(
            "SELECT * FROM trades WHERE date BETWEEN ? AND ? ORDER BY id DESC LIMIT ?",
            (start_date, end_date, limit)
        )
        rows = [dict(row) for row in cursor.fetchall()]
        conn.close()
        return rows
    except Exception as e:
        logger.error(f"query_trades_range error: {e}")
        return [{"error": str(e)}]
