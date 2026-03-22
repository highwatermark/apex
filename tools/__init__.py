"""APEX-1 Tool Registry — ALL_TOOLS list + TOOL_REGISTRY dict.

Every function in every tools file must be registered here.
If it's not in ALL_TOOLS, Claude can't call it.
"""

from tools.memory import (
    read_state,
    write_state,
    read_patterns,
    write_pattern,
    read_signal_performance,
    update_signal_performance,
)
from tools.market import get_regime, get_price_data, get_earnings_blackout
from tools.options_flow import get_unusual_whales_flow
from tools.alpaca import (
    get_account,
    get_positions,
    get_option_chain,
    place_option_order,
    close_position,
    close_all_positions,
    get_order_status,
    cancel_order,
)
from tools.ml_signal import get_ml_signals
from tools.telegram import send_telegram
from tools.trades_db import query_trades, query_trades_range
from council.tools import (
    council_pre_trade_review,
    council_post_trade_review,
    council_daily_review,
    council_evolution_review,
)

# Function registry — maps tool name to callable
TOOL_REGISTRY = {
    "read_state": read_state,
    "write_state": write_state,
    "read_patterns": read_patterns,
    "write_pattern": write_pattern,
    "read_signal_performance": read_signal_performance,
    "update_signal_performance": update_signal_performance,
    "get_regime": get_regime,
    "get_price_data": get_price_data,
    "get_earnings_blackout": get_earnings_blackout,
    "get_unusual_whales_flow": get_unusual_whales_flow,
    "get_account": get_account,
    "get_positions": get_positions,
    "get_option_chain": get_option_chain,
    "place_option_order": place_option_order,
    "close_position": close_position,
    "close_all_positions": close_all_positions,
    "get_order_status": get_order_status,
    "cancel_order": cancel_order,
    "get_ml_signals": get_ml_signals,
    "send_telegram": send_telegram,
    "council_pre_trade_review": council_pre_trade_review,
    "council_post_trade_review": council_post_trade_review,
    "council_daily_review": council_daily_review,
    "council_evolution_review": council_evolution_review,
    "query_trades": query_trades,
    "query_trades_range": query_trades_range,
}

# Anthropic tool definitions — Claude reads these descriptions to decide which tool to use
ALL_TOOLS = [
    # === MEMORY TOOLS ===
    {
        "name": "read_state",
        "description": "Read working memory (apex_state.json). Always call this first in every session to know your current capital, open positions, signal weights, day number, last regime, halt flags, and your own notes from previous sessions.",
        "input_schema": {
            "type": "object",
            "properties": {},
            "required": [],
        },
    },
    {
        "name": "write_state",
        "description": "Merge updates into working memory and persist to disk. Call at the end of every session with all capital, position, and notes changes. This is how your memory survives across wake-ups. Pass a dict of fields to update — only those fields will be changed.",
        "input_schema": {
            "type": "object",
            "properties": {
                "updates": {
                    "type": "object",
                    "description": "Dict of fields to merge into state. Examples: {'agent_notes': '...', 'day_number': 2, 'live_capital_current_usd': 215.50}",
                },
            },
            "required": ["updates"],
        },
    },
    {
        "name": "read_patterns",
        "description": "Read your pattern library — patterns you have discovered and written from past trading. Check this before every trade to see if today's setup matches a known pattern. Only use medium/high confidence patterns for live capital.",
        "input_schema": {
            "type": "object",
            "properties": {},
            "required": [],
        },
    },
    {
        "name": "write_pattern",
        "description": "Write a newly discovered trading pattern to permanent memory. Only call when you have at least 5 historical trades supporting it. Required fields in pattern dict: observation, win_rate, sample_size, avg_return_pct, confidence ('low'|'medium'|'high').",
        "input_schema": {
            "type": "object",
            "properties": {
                "pattern": {
                    "type": "object",
                    "description": "Pattern dict with observation, win_rate, sample_size, avg_return_pct, confidence",
                    "properties": {
                        "observation": {"type": "string"},
                        "win_rate": {"type": "number"},
                        "sample_size": {"type": "integer"},
                        "avg_return_pct": {"type": "number"},
                        "confidence": {"type": "string", "enum": ["low", "medium", "high"]},
                    },
                    "required": ["observation", "win_rate", "sample_size", "avg_return_pct", "confidence"],
                },
            },
            "required": ["pattern"],
        },
    },
    {
        "name": "read_signal_performance",
        "description": "Read rolling attribution stats per signal source. Use this in every evolution cycle and postmarket session to check which signals are working and which are decaying. Returns win rates for: unusual_whales, ml_signal, price_momentum, dual_source_uw_ml, triple_source_all.",
        "input_schema": {
            "type": "object",
            "properties": {},
            "required": [],
        },
    },
    {
        "name": "update_signal_performance",
        "description": "Update rolling win rate for a signal source after a trade closes. Call this in postmarket for every closed trade. Source must be one of: 'unusual_whales', 'ml_signal', 'price_momentum', 'dual_source_uw_ml', 'triple_source_all'.",
        "input_schema": {
            "type": "object",
            "properties": {
                "source": {
                    "type": "string",
                    "description": "Signal source name",
                    "enum": ["unusual_whales", "ml_signal", "price_momentum", "dual_source_uw_ml", "triple_source_all"],
                },
                "won": {
                    "type": "boolean",
                    "description": "Whether this trade was a winner",
                },
                "return_pct": {
                    "type": "number",
                    "description": "Return percentage of the trade (e.g., 80.0 for +80%, -40.0 for -40%)",
                },
            },
            "required": ["source", "won", "return_pct"],
        },
    },

    # === MARKET TOOLS ===
    {
        "name": "get_regime",
        "description": "Classify current market regime as RISK_ON, NEUTRAL, or RISK_OFF. Call this first in pre-market. Uses VIX level and SPY vs SMA20/SMA50. Never trade in RISK_OFF. Reduce size by 50% in NEUTRAL.",
        "input_schema": {
            "type": "object",
            "properties": {},
            "required": [],
        },
    },
    {
        "name": "get_price_data",
        "description": "Return momentum and structure data for a specific ticker. Includes current_price, SMA20/50, volume_ratio vs 20d avg, 5m and 1h momentum alignment, IV rank estimate, and opening range breakout detection. Call this for each trade candidate to confirm momentum is aligned before entering.",
        "input_schema": {
            "type": "object",
            "properties": {
                "ticker": {
                    "type": "string",
                    "description": "Stock ticker symbol (e.g., 'NVDA', 'AAPL')",
                },
            },
            "required": ["ticker"],
        },
    },
    {
        "name": "get_earnings_blackout",
        "description": "Check earnings dates for a list of tickers. Returns blackout=True if earnings are within 3 calendar days. NEVER trade a blacked-out ticker — earnings introduce binary risk that destroys edge.",
        "input_schema": {
            "type": "object",
            "properties": {
                "tickers": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "List of ticker symbols to check",
                },
            },
            "required": ["tickers"],
        },
    },

    # === OPTIONS FLOW ===
    {
        "name": "get_unusual_whales_flow",
        "description": "Pull filtered options flow from Unusual Whales API. Pre-filtered to: calls only, premium > $50K, 3-14 DTE, sweeps only (no blocks). Each entry scored 0.0-1.0 including sweep concentration boost. Score threshold for consideration: 0.65+. Returns list sorted by score descending.",
        "input_schema": {
            "type": "object",
            "properties": {
                "lookback_hours": {
                    "type": "integer",
                    "description": "How many hours back to look for flow (default 16)",
                    "default": 16,
                },
            },
            "required": [],
        },
    },

    # === ALPACA EXECUTION ===
    {
        "name": "get_account",
        "description": "Get current Alpaca account state: equity, buying_power, cash, portfolio_value. Call this at the start of every trading session to know exactly what capital you have to work with.",
        "input_schema": {
            "type": "object",
            "properties": {
                "is_paper": {
                    "type": "boolean",
                    "description": "Use paper account (default true, forced true if LIVE_TRADING_ENABLED != true)",
                    "default": True,
                },
            },
            "required": [],
        },
    },
    {
        "name": "get_positions",
        "description": "Get all open positions with current P&L. Returns symbol, qty, market_value, unrealized_pl, unrealized_plpc, avg_entry_price. Check this in every monitor session against stop (-40%) and target (+80%) thresholds.",
        "input_schema": {
            "type": "object",
            "properties": {
                "is_paper": {
                    "type": "boolean",
                    "description": "Use paper account (default true)",
                    "default": True,
                },
            },
            "required": [],
        },
    },
    {
        "name": "get_option_chain",
        "description": "Get available options contracts for a ticker and expiry date. Returns contract_symbol, strike, bid, ask, mid, estimated_delta, iv, open_interest, volume. Use this to select the specific contract before placing an order. Target delta 0.30-0.55, slightly OTM.",
        "input_schema": {
            "type": "object",
            "properties": {
                "ticker": {
                    "type": "string",
                    "description": "Stock ticker symbol",
                },
                "expiry_date": {
                    "type": "string",
                    "description": "Target expiry date in YYYY-MM-DD format",
                },
            },
            "required": ["ticker", "expiry_date"],
        },
    },
    {
        "name": "place_option_order",
        "description": "Place an ASK-side limit order for an options contract. Safety checks enforced: DTE >= 3, calls only, max $40 premium (live) or $160 (paper). Logs to trades.db and sends Telegram audit immediately. Pass signal metadata for attribution tracking.",
        "input_schema": {
            "type": "object",
            "properties": {
                "contract_symbol": {
                    "type": "string",
                    "description": "OCC option symbol (e.g., 'NVDA260328C00145000')",
                },
                "quantity": {
                    "type": "integer",
                    "description": "Number of contracts to buy",
                },
                "limit_price": {
                    "type": "number",
                    "description": "Limit price per contract (ASK-side, max $0.02 above mid)",
                },
                "is_paper": {
                    "type": "boolean",
                    "description": "Paper trade (default true)",
                    "default": True,
                },
                "signal_sources": {
                    "type": "string",
                    "description": "Comma-separated signal sources that triggered this trade (e.g., 'unusual_whales,ml_signal')",
                },
                "conviction_score": {
                    "type": "number",
                    "description": "Your conviction score for this trade (0.0-1.0)",
                },
                "uw_score": {"type": "number", "description": "Unusual Whales score if applicable"},
                "uw_sweep_concentration": {"type": "integer", "description": "Number of sweeps on this ticker in 90min"},
                "ml_confidence": {"type": "number", "description": "ML signal confidence if applicable"},
                "ml_decay_flag": {"type": "boolean", "description": "Whether ML signal had decay flag"},
                "momentum_aligned": {"type": "boolean", "description": "Whether momentum was aligned at entry"},
                "regime_at_entry": {"type": "string", "description": "Market regime at entry time"},
            },
            "required": ["contract_symbol", "quantity", "limit_price"],
        },
    },
    {
        "name": "close_position",
        "description": "Close a specific options position at market price. Logs exit to trades.db with P&L and sends Telegram audit. Use when a position hits +80% target, -40% stop, or for force close.",
        "input_schema": {
            "type": "object",
            "properties": {
                "contract_symbol": {
                    "type": "string",
                    "description": "OCC option symbol of the position to close",
                },
                "is_paper": {
                    "type": "boolean",
                    "description": "Paper account (default true)",
                    "default": True,
                },
                "exit_reason": {
                    "type": "string",
                    "description": "Reason for closing: 'target_hit', 'stop_hit', 'force_close_3:45pm', 'risk_halt', etc.",
                },
            },
            "required": ["contract_symbol"],
        },
    },
    {
        "name": "close_all_positions",
        "description": "Close ALL open positions at market price. Used for force-close at 3:45pm ET (no exceptions, no overnight holds) and risk halts. Calls close_position for each position. Returns total P&L summary.",
        "input_schema": {
            "type": "object",
            "properties": {
                "is_paper": {
                    "type": "boolean",
                    "description": "Default None: closes both paper and live. Pass True/False to target one account.",
                },
            },
            "required": [],
        },
    },
    {
        "name": "get_order_status",
        "description": "Check the status of a pending order: filled, pending, cancelled, rejected. Use to confirm fills after placing orders.",
        "input_schema": {
            "type": "object",
            "properties": {
                "order_id": {
                    "type": "string",
                    "description": "Alpaca order ID",
                },
                "is_paper": {
                    "type": "boolean",
                    "description": "Paper account (default true)",
                    "default": True,
                },
            },
            "required": ["order_id"],
        },
    },
    {
        "name": "cancel_order",
        "description": "Cancel a pending order that hasn't filled. Use when an entry hasn't filled within 5 minutes — don't chase entries.",
        "input_schema": {
            "type": "object",
            "properties": {
                "order_id": {
                    "type": "string",
                    "description": "Alpaca order ID to cancel",
                },
                "is_paper": {
                    "type": "boolean",
                    "description": "Paper account (default true)",
                    "default": True,
                },
            },
            "required": ["order_id"],
        },
    },

    # === ML SIGNAL ===
    {
        "name": "get_ml_signals",
        "description": "Read autoresearch ML signals with freshness and decay checks. Rejects signals > 4 hours old. Checks signal_performance.json for ML decay: high severity (win_rate < 40% over 10+ trades) means skip ML entirely, medium severity (< 50%) means require UW confirmation. Returns signals list, decay_flag, severity, and recommendation.",
        "input_schema": {
            "type": "object",
            "properties": {},
            "required": [],
        },
    },

    # === TELEGRAM ===
    {
        "name": "send_telegram",
        "description": "Send an audit log message to the APEX-1 Telegram channel. This is NOT an approval gate — trades are placed BEFORE the Telegram message, not after. Use for: session briefs, trade confirmations, position updates, daily P&L reports, evolution summaries, risk events.",
        "input_schema": {
            "type": "object",
            "properties": {
                "message": {
                    "type": "string",
                    "description": "Message text to send. Use structured format for readability.",
                },
            },
            "required": ["message"],
        },
    },

    # === COUNCIL REVIEW TOOLS ===
    {
        "name": "council_pre_trade_review",
        "description": "MANDATORY before placing any order. Runs Risk Officer and Signal Auditor reviewers that adversarially challenge your trade proposal. Returns a verdict: APPROVE (proceed), CONCERN (proceed with logged concern), or BLOCK (do NOT place the order). If verdict is BLOCK, you must skip this trade and log why in agent_notes. Pass all available signal and account data for a thorough review.",
        "input_schema": {
            "type": "object",
            "properties": {
                "ticker": {"type": "string", "description": "Stock ticker symbol"},
                "contract_symbol": {"type": "string", "description": "OCC option symbol"},
                "quantity": {"type": "integer", "description": "Number of contracts"},
                "limit_price": {"type": "number", "description": "Limit price per contract"},
                "total_premium": {"type": "number", "description": "Total premium in dollars (limit_price * quantity * 100)"},
                "is_paper": {"type": "boolean", "description": "Paper or live trade", "default": True},
                "signal_sources": {"type": "string", "description": "Comma-separated signal sources"},
                "uw_score": {"type": "number", "description": "Unusual Whales score (0.0-1.0)"},
                "uw_sweep_count": {"type": "integer", "description": "Number of sweeps in 90min window"},
                "ml_confidence": {"type": "number", "description": "ML signal confidence (0.0-1.0)"},
                "ml_decay_flag": {"type": "boolean", "description": "Whether ML has decay flag"},
                "momentum_5m": {"type": "string", "description": "'aligned' or 'not_aligned'"},
                "momentum_1h": {"type": "string", "description": "'aligned' or 'not_aligned'"},
                "regime": {"type": "string", "description": "Current market regime"},
                "vix": {"type": "number", "description": "Current VIX level"},
                "daily_pnl_pct": {"type": "number", "description": "Current daily P&L as percentage"},
                "open_positions_count": {"type": "integer", "description": "Number of currently open positions"},
                "live_capital_current": {"type": "number", "description": "Current live capital in USD"},
                "pattern_match": {"type": "string", "description": "Description of matching pattern if any"},
                "signal_performance": {"type": "object", "description": "Current signal_performance.json data"},
            },
            "required": ["ticker", "contract_symbol", "quantity", "limit_price", "total_premium"],
        },
    },
    {
        "name": "council_post_trade_review",
        "description": "Run after every trade closes. The Trade Reviewer assesses entry quality, exit quality, signal attribution, and whether the outcome was luck or edge. Use the output to refine your pattern observations and update agent_notes with lessons learned.",
        "input_schema": {
            "type": "object",
            "properties": {
                "ticker": {"type": "string", "description": "Stock ticker"},
                "contract_symbol": {"type": "string", "description": "OCC option symbol"},
                "entry_price": {"type": "number", "description": "Entry price per contract"},
                "exit_price": {"type": "number", "description": "Exit price per contract"},
                "pnl_dollar": {"type": "number", "description": "P&L in dollars"},
                "pnl_pct": {"type": "number", "description": "P&L as percentage"},
                "exit_reason": {"type": "string", "description": "Why the trade was closed"},
                "signal_sources": {"type": "string", "description": "Signal sources that triggered entry"},
                "regime_at_entry": {"type": "string", "description": "Regime when trade was entered"},
                "momentum_at_entry": {"type": "string", "description": "Momentum state at entry"},
                "duration_minutes": {"type": "integer", "description": "How long position was held"},
                "signal_performance": {"type": "object", "description": "Current signal_performance.json data"},
            },
            "required": ["ticker", "contract_symbol", "entry_price", "exit_price", "pnl_dollar", "pnl_pct", "exit_reason"],
        },
    },
    {
        "name": "council_daily_review",
        "description": "Run during postmarket session. The Performance Analyst reviews the full day: P&L attribution by signal source, signal decay detection, regime accuracy, trade frequency, capital trajectory, and pattern library health. Use the output to inform your postmarket reflection and state updates.",
        "input_schema": {
            "type": "object",
            "properties": {
                "date": {"type": "string", "description": "Today's date (YYYY-MM-DD)"},
                "trades_today": {"type": "array", "description": "List of trade dicts from today", "items": {"type": "object"}},
                "daily_pnl_dollar": {"type": "number", "description": "Total daily P&L in dollars"},
                "daily_pnl_pct": {"type": "number", "description": "Total daily P&L as percentage"},
                "regime_history": {"type": "string", "description": "Regime classifications throughout the day"},
                "live_capital_start": {"type": "number", "description": "Live capital at start of day"},
                "live_capital_end": {"type": "number", "description": "Live capital at end of day"},
                "paper_pnl": {"type": "number", "description": "Paper account P&L today"},
                "signal_performance": {"type": "object", "description": "Current signal_performance.json data"},
                "pattern_library": {"type": "object", "description": "Current pattern_library.json data"},
                "trades_won": {"type": "integer", "description": "Number of winning trades today"},
                "trades_lost": {"type": "integer", "description": "Number of losing trades today"},
                "consecutive_losing_days": {"type": "integer", "description": "Number of consecutive losing days including today"},
            },
            "required": ["date"],
        },
    },
    {
        "name": "council_evolution_review",
        "description": "MANDATORY before applying weight changes in evolution sessions. The Evolution Validator challenges proposed signal weight changes and pattern updates for statistical validity. If verdict is BLOCK, do NOT apply the proposed changes — use the validator's feedback to revise your proposal. Prevents overfitting, premature optimization, and strategy drift.",
        "input_schema": {
            "type": "object",
            "properties": {
                "cycle_number": {"type": "integer", "description": "Current evolution cycle number"},
                "current_weights": {"type": "object", "description": "Current signal_weights dict"},
                "proposed_weights": {"type": "object", "description": "Your proposed new signal_weights dict"},
                "weight_change_reasoning": {"type": "string", "description": "Your reasoning for the proposed changes — must cite specific trade data"},
                "trades_last_5_days": {"type": "array", "description": "List of trade dicts from last 5 trading days", "items": {"type": "object"}},
                "signal_performance": {"type": "object", "description": "Current signal_performance.json data"},
                "pattern_promotions": {"type": "array", "description": "Patterns being promoted to higher confidence", "items": {"type": "object"}},
                "pattern_demotions": {"type": "array", "description": "Patterns being demoted or deactivated", "items": {"type": "object"}},
                "hypothesis": {"type": "string", "description": "Your hypothesis for the next evolution cycle"},
                "total_trades_all_time": {"type": "integer", "description": "Total trade count across all time"},
            },
            "required": ["cycle_number", "current_weights", "proposed_weights", "weight_change_reasoning"],
        },
    },

    # === EPISODIC MEMORY — TRADE HISTORY ===
    {
        "name": "query_trades",
        "description": "Query your trade history from the episodic memory database. Returns today's trades by default, or trades for a specific date. Use this in postmarket to review what happened, compute win rates, and attribute signals. Each trade includes entry/exit prices, P&L, signal sources, and regime at entry.",
        "input_schema": {
            "type": "object",
            "properties": {
                "date": {"type": "string", "description": "Date in YYYY-MM-DD format. Default: today."},
                "limit": {"type": "integer", "description": "Max trades to return. Default: 50."},
            },
            "required": [],
        },
    },
    {
        "name": "query_trades_range",
        "description": "Query trades over a date range. Used in evolution cycles to analyze 5-day performance, compute signal attribution, and discover patterns. Returns all trades between start and end dates.",
        "input_schema": {
            "type": "object",
            "properties": {
                "start_date": {"type": "string", "description": "Start date YYYY-MM-DD"},
                "end_date": {"type": "string", "description": "End date YYYY-MM-DD"},
                "limit": {"type": "integer", "description": "Max trades. Default: 200."},
            },
            "required": ["start_date", "end_date"],
        },
    },
]
