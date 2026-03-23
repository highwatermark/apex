"""APEX-1 SQLite schema — auto-creates tables on first run."""

import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).parent / "trades.db"


def init_db():
    """Create all tables if they don't exist."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS trades (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            date TEXT NOT NULL,
            ticker TEXT NOT NULL,
            contract_symbol TEXT,
            direction TEXT DEFAULT 'call',
            entry_price REAL,
            exit_price REAL,
            quantity INTEGER,
            premium_paid REAL,
            premium_received REAL,
            pnl_dollar REAL,
            pnl_pct REAL,
            exit_reason TEXT,
            signal_sources TEXT,
            conviction_score REAL,
            uw_score REAL,
            uw_sweep_concentration INTEGER,
            ml_confidence REAL,
            ml_decay_flag INTEGER DEFAULT 0,
            momentum_aligned INTEGER,
            is_paper INTEGER DEFAULT 0,
            entry_time TEXT,
            exit_time TEXT,
            regime_at_entry TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS daily_summary (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            date TEXT UNIQUE NOT NULL,
            regime TEXT,
            live_start REAL, live_end REAL, live_pnl REAL,
            paper_pnl REAL,
            trades_taken INTEGER, trades_won INTEGER, trades_lost INTEGER,
            win_rate REAL,
            evolution_ran INTEGER DEFAULT 0,
            notes TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS evolution_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            cycle_number INTEGER,
            date TEXT,
            old_weights TEXT, new_weights TEXT,
            hypothesis TEXT,
            trades_scored INTEGER,
            sharpe_5day REAL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)

    cursor.execute("CREATE INDEX IF NOT EXISTS idx_trades_contract ON trades(contract_symbol)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_trades_date ON trades(date)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_trades_open ON trades(exit_price) WHERE exit_price IS NULL")

    conn.commit()
    conn.close()
    print(f"[APEX-1] Database initialized at {DB_PATH}")


if __name__ == "__main__":
    init_db()
