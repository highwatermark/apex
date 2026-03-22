"""Test trade history query tool."""
import sqlite3
import json
from datetime import datetime
from pathlib import Path


def _create_test_db(tmp_path):
    """Helper to create a test trades.db with sample data."""
    db_path = tmp_path / "trades.db"
    conn = sqlite3.connect(db_path)
    conn.execute("""CREATE TABLE trades (
        id INTEGER PRIMARY KEY AUTOINCREMENT, date TEXT NOT NULL, ticker TEXT NOT NULL,
        contract_symbol TEXT, direction TEXT DEFAULT 'call', entry_price REAL,
        exit_price REAL, quantity INTEGER, premium_paid REAL, premium_received REAL,
        pnl_dollar REAL, pnl_pct REAL, exit_reason TEXT, signal_sources TEXT,
        conviction_score REAL, uw_score REAL, uw_sweep_concentration INTEGER,
        ml_confidence REAL, ml_decay_flag INTEGER DEFAULT 0, momentum_aligned INTEGER,
        is_paper INTEGER DEFAULT 0, entry_time TEXT, exit_time TEXT,
        regime_at_entry TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP
    )""")
    today = datetime.now().strftime("%Y-%m-%d")
    conn.execute(
        "INSERT INTO trades (date, ticker, contract_symbol, direction, entry_price, exit_price, pnl_dollar, pnl_pct, signal_sources, is_paper, quantity) VALUES (?, 'SPY', 'SPY260327C00655000', 'call', 0.35, 0.63, 28.0, 0.80, 'unusual_whales,ml_signal', 1, 1)",
        (today,)
    )
    conn.execute(
        "INSERT INTO trades (date, ticker, contract_symbol, direction, entry_price, is_paper, quantity) VALUES ('2026-03-01', 'NVDA', 'NVDA260307C00145000', 'call', 0.50, 1, 1)",
    )
    conn.commit()
    conn.close()
    return db_path


def test_query_trades_returns_todays_trades(tmp_path):
    db_path = _create_test_db(tmp_path)
    import tools.trades_db as tdb
    original_path = tdb.DB_PATH
    tdb.DB_PATH = db_path
    today = datetime.now().strftime("%Y-%m-%d")
    result = tdb.query_trades(date=today)
    tdb.DB_PATH = original_path
    assert len(result) == 1
    assert result[0]["ticker"] == "SPY"
    assert result[0]["pnl_dollar"] == 28.0


def test_query_trades_range(tmp_path):
    db_path = _create_test_db(tmp_path)
    import tools.trades_db as tdb
    original_path = tdb.DB_PATH
    tdb.DB_PATH = db_path
    result = tdb.query_trades_range("2026-01-01", "2026-12-31")
    tdb.DB_PATH = original_path
    assert len(result) == 2  # Both trades in range


def test_query_trades_empty_date(tmp_path):
    db_path = _create_test_db(tmp_path)
    import tools.trades_db as tdb
    original_path = tdb.DB_PATH
    tdb.DB_PATH = db_path
    result = tdb.query_trades(date="2020-01-01")  # No trades on this date
    tdb.DB_PATH = original_path
    assert result == []


def test_log_trade_exit_updates_correct_row(tmp_path):
    """Trade exit should update the most recent open trade for that symbol."""
    import sqlite3
    db_path = tmp_path / "trades.db"
    conn = sqlite3.connect(db_path)
    conn.execute("""CREATE TABLE trades (
        id INTEGER PRIMARY KEY AUTOINCREMENT, contract_symbol TEXT,
        exit_price REAL, premium_received REAL, pnl_dollar REAL,
        pnl_pct REAL, exit_reason TEXT, exit_time TEXT, quantity INTEGER DEFAULT 1
    )""")
    conn.execute("INSERT INTO trades (contract_symbol, quantity) VALUES ('SPY260327C00655000', 2)")
    conn.execute("INSERT INTO trades (contract_symbol, quantity) VALUES ('SPY260327C00655000', 1)")
    conn.commit()
    conn.close()

    import tools.alpaca as alp
    original_path = alp.DB_PATH
    alp.DB_PATH = db_path

    alp._log_trade_exit("SPY260327C00655000", 0.63, 28.0, 0.80, "target_hit")
    alp.DB_PATH = original_path

    conn = sqlite3.connect(db_path)
    rows = conn.execute("SELECT id, exit_price, exit_reason, premium_received FROM trades ORDER BY id").fetchall()
    conn.close()

    assert rows[0][1] is None, "Row 1 should NOT be updated"
    assert rows[1][1] == 0.63, "Row 2 (most recent) should be updated"
    assert rows[1][2] == "target_hit"
    assert rows[1][3] == 63.0, "premium_received should be exit_price * qty * 100 = 0.63 * 1 * 100"
