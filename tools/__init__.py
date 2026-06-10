"""APEX-1 Tool Registry — ALL_TOOLS list + TOOL_REGISTRY dict.

Every function in every tools file must be registered here.
If it's not in ALL_TOOLS, Claude can't call it.

Signal stack: GEX (dealer-gamma map) + momentum, computed entirely from Alpaca.
No external signal vendors.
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
from tools.gex import compute_gex
from tools.signal import get_signals
from tools.alpaca import (
    get_account,
    get_positions,
    get_option_chain,
    suggest_position_size,
    place_option_order,
    close_position,
    close_all_positions,
    get_order_status,
    cancel_order,
)
from tools.telegram import send_telegram
from tools.trades_db import query_trades, query_trades_range
from council.tools import (
    council_post_trade_review,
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
    "compute_gex": compute_gex,
    "get_signals": get_signals,
    "get_account": get_account,
    "get_positions": get_positions,
    "get_option_chain": get_option_chain,
    "suggest_position_size": suggest_position_size,
    "place_option_order": place_option_order,
    "close_position": close_position,
    "close_all_positions": close_all_positions,
    "get_order_status": get_order_status,
    "cancel_order": cancel_order,
    "send_telegram": send_telegram,
    "council_post_trade_review": council_post_trade_review,
    "council_evolution_review": council_evolution_review,
    "query_trades": query_trades,
    "query_trades_range": query_trades_range,
}

# Signal attribution sources tracked in signal_performance.json
SIGNAL_SOURCES = ["gex_breakout", "gex_drift", "momentum", "combined"]

# Anthropic tool definitions — Claude reads these descriptions to decide which tool to use
ALL_TOOLS = [
    # === MEMORY TOOLS ===
    {
        "name": "read_state",
        "description": "Read working memory (apex_state.json). Always call this first in every session to know your current capital, open positions, signal weights, day number, last regime, halt flags, and your own notes from previous sessions.",
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "write_state",
        "description": "Merge updates into working memory and persist to disk. Call at the end of every session with all capital, position, and notes changes. This is how your memory survives across wake-ups. Pass a dict of fields to update — only those fields will be changed.",
        "input_schema": {
            "type": "object",
            "properties": {
                "updates": {
                    "type": "object",
                    "description": "Dict of fields to merge into state. Examples: {'agent_notes': '...', 'day_number': 2, 'paper_capital_current_usd': 129100.0}",
                },
            },
            "required": ["updates"],
        },
    },
    {
        "name": "read_patterns",
        "description": "Read your pattern library — patterns you have discovered and written from past trading. Check this before every trade to see if today's setup matches a known pattern. Only use medium/high confidence patterns for live capital.",
        "input_schema": {"type": "object", "properties": {}, "required": []},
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
        "description": "Read rolling attribution stats per signal source. Use this in every evolution cycle and postmarket session to check which signals are working and which are decaying. Returns win rates for: gex_breakout, gex_drift, momentum, combined.",
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "update_signal_performance",
        "description": "Update rolling win rate for a signal source after a trade closes. Call this in postmarket for every closed trade, once per source that fired. Source must be one of: 'gex_breakout', 'gex_drift', 'momentum', 'combined'.",
        "input_schema": {
            "type": "object",
            "properties": {
                "source": {
                    "type": "string",
                    "description": "Signal source name",
                    "enum": ["gex_breakout", "gex_drift", "momentum", "combined"],
                },
                "won": {"type": "boolean", "description": "Whether this trade was a winner"},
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
        "description": "Classify current market regime as RISK_ON, NEUTRAL, or RISK_OFF. Call this first in pre-market. Uses SPY ATM implied volatility (a VIX-like number, since Alpaca has no VIX) and SPY vs SMA20/SMA50. Never trade in RISK_OFF. Reduce size by 50% in NEUTRAL.",
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "get_price_data",
        "description": "Return momentum and structure data for a specific ticker from Alpaca bars. Includes current_price, SMA20/50, volume_ratio vs 20d avg, 5m and 1h momentum alignment, opening range breakout detection, and above_sma flags. Call for each candidate to confirm the momentum trigger before entering.",
        "input_schema": {
            "type": "object",
            "properties": {
                "ticker": {"type": "string", "description": "Stock ticker symbol (e.g., 'SPY', 'QQQ')"},
            },
            "required": ["ticker"],
        },
    },
    {
        "name": "get_earnings_blackout",
        "description": "Check earnings-blackout status for a list of tickers. ETFs/indexes are always exempt (no earnings). Single names are fail-closed (blackout=True) because no forward-earnings source is wired after removing yfinance. NEVER trade a blacked-out ticker.",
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

    # === SIGNAL: GEX + MOMENTUM ===
    {
        "name": "compute_gex",
        "description": "Build the dealer-gamma exposure (GEX) map for one underlying from Alpaca open interest. Returns spot, net_gex, gamma_regime ('positive' = pinning/mean-reversion, 'negative' = trending/breakout), zero_gamma_flip price, and call_wall / put_wall strikes. This is the leading structural signal — read it to understand where price is likely to pin or accelerate before it moves.",
        "input_schema": {
            "type": "object",
            "properties": {
                "ticker": {"type": "string", "description": "Underlying symbol (e.g., 'SPY')"},
            },
            "required": ["ticker"],
        },
    },
    {
        "name": "get_signals",
        "description": "Read today's pre-scored GEX + momentum candidates (state/signals.json), with a freshness check (rejects signals > 4h old) and performance-decay gating. Returns a ranked list of long-call candidates with setup ('negative_gamma_breakout' or 'positive_gamma_drift'), confidence, gamma levels, momentum state, and a target expiry. Also returns decay_flag/severity from signal_performance.",
        "input_schema": {"type": "object", "properties": {}, "required": []},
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
                "is_paper": {"type": "boolean", "description": "Use paper account (default true)", "default": True},
            },
            "required": [],
        },
    },
    {
        "name": "get_option_chain",
        "description": "Get available CALL contracts for a ticker near an expiry date, from Alpaca. Returns contract_symbol, strike, bid, ask, mid, estimated_delta, iv, open_interest. bid/ask are approximate (derived from EOD close); IV and delta are computed locally. Use this to select the specific contract before placing an order. Target delta 0.30-0.55, slightly OTM.",
        "input_schema": {
            "type": "object",
            "properties": {
                "ticker": {"type": "string", "description": "Stock ticker symbol"},
                "expiry_date": {"type": "string", "description": "Target expiry date in YYYY-MM-DD format"},
            },
            "required": ["ticker", "expiry_date"],
        },
    },
    {
        "name": "suggest_position_size",
        "description": "Recommend a contract quantity using compounding-aware fixed-fractional sizing: risk RISK_FRACTION (1%) of current equity per trade, derived from the -40% stop, clamped to the hard premium ceiling. Call this before place_option_order to size the trade. Returns recommended_quantity and whether the premium ceiling is the binding constraint.",
        "input_schema": {
            "type": "object",
            "properties": {
                "limit_price": {"type": "number", "description": "Intended limit price per contract"},
                "is_paper": {"type": "boolean", "description": "Paper account (default true)", "default": True},
            },
            "required": ["limit_price"],
        },
    },
    {
        "name": "place_option_order",
        "description": "Place an ASK-side limit order for a CALL options contract. Safety checks enforced in code: DTE >= 3, calls only, max $40 premium (live) or $160 (paper), max 3 open positions, daily drawdown halt. Logs to trades.db and sends Telegram audit immediately. Pass signal metadata for attribution.",
        "input_schema": {
            "type": "object",
            "properties": {
                "contract_symbol": {"type": "string", "description": "OCC option symbol (e.g., 'SPY260619C00740000')"},
                "quantity": {"type": "integer", "description": "Number of contracts (use suggest_position_size)"},
                "limit_price": {"type": "number", "description": "Limit price per contract (ASK-side, max $0.02 above mid)"},
                "is_paper": {"type": "boolean", "description": "Paper trade (default true)", "default": True},
                "signal_sources": {"type": "string", "description": "Comma-separated sources that fired (e.g., 'gex_breakout,momentum')"},
                "conviction_score": {"type": "number", "description": "Your conviction for this trade (0.0-1.0)"},
                "signal_confidence": {"type": "number", "description": "Confidence from get_signals for this candidate"},
                "gex_net": {"type": "number", "description": "Net GEX value at entry from compute_gex"},
                "gamma_regime": {"type": "string", "description": "'positive' or 'negative' gamma regime at entry"},
                "momentum_aligned": {"type": "boolean", "description": "Whether momentum was aligned at entry"},
                "regime_at_entry": {"type": "string", "description": "Market regime (RISK_ON/NEUTRAL) at entry"},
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
                "contract_symbol": {"type": "string", "description": "OCC option symbol of the position to close"},
                "is_paper": {"type": "boolean", "description": "Paper account (default true)", "default": True},
                "exit_reason": {"type": "string", "description": "Reason: 'target_hit', 'stop_hit', 'force_close_3:45pm', 'risk_halt', etc."},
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
                "is_paper": {"type": "boolean", "description": "Default None: closes both paper and live. Pass True/False to target one account."},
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
                "order_id": {"type": "string", "description": "Alpaca order ID"},
                "is_paper": {"type": "boolean", "description": "Paper account (default true)", "default": True},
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
                "order_id": {"type": "string", "description": "Alpaca order ID to cancel"},
                "is_paper": {"type": "boolean", "description": "Paper account (default true)", "default": True},
            },
            "required": ["order_id"],
        },
    },

    # === TELEGRAM ===
    {
        "name": "send_telegram",
        "description": "Send an audit log message to the APEX-1 Telegram channel. This is NOT an approval gate — trades are placed BEFORE the Telegram message, not after. Use for: session briefs, trade confirmations, position updates, daily P&L reports, evolution summaries, risk events.",
        "input_schema": {
            "type": "object",
            "properties": {
                "message": {"type": "string", "description": "Message text to send. Use structured format for readability."},
            },
            "required": ["message"],
        },
    },

    # === COUNCIL REVIEW TOOLS ===
    # Signal Gate and Risk Gate are inline prompt skills (see prompts/trading.md).
    # Daily Analyst is an inline prompt skill (see prompts/postmarket.md).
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
        "name": "council_evolution_review",
        "description": "MANDATORY before applying weight changes in evolution sessions. The Evolution Validator challenges proposed signal weight changes and pattern updates for statistical validity. If verdict is BLOCK, do NOT apply the proposed changes — use the validator's feedback to revise. Prevents overfitting and premature optimization. Do not run weight changes until the minimum-trades gate is met.",
        "input_schema": {
            "type": "object",
            "properties": {
                "cycle_number": {"type": "integer", "description": "Current evolution cycle number"},
                "current_weights": {"type": "object", "description": "Current signal_weights dict"},
                "proposed_weights": {"type": "object", "description": "Your proposed new signal_weights dict"},
                "weight_change_reasoning": {"type": "string", "description": "Reasoning — must cite specific trade data"},
                "trades_last_5_days": {"type": "array", "description": "List of trade dicts from last 5 trading days", "items": {"type": "object"}},
                "signal_performance": {"type": "object", "description": "Current signal_performance.json data"},
                "pattern_promotions": {"type": "array", "description": "Patterns being promoted", "items": {"type": "object"}},
                "pattern_demotions": {"type": "array", "description": "Patterns being demoted/deactivated", "items": {"type": "object"}},
                "hypothesis": {"type": "string", "description": "Your hypothesis for the next cycle"},
                "total_trades_all_time": {"type": "integer", "description": "Total trade count across all time"},
            },
            "required": ["cycle_number", "current_weights", "proposed_weights", "weight_change_reasoning"],
        },
    },

    # === EPISODIC MEMORY — TRADE HISTORY ===
    {
        "name": "query_trades",
        "description": "Query your trade history from the episodic memory database. Returns today's trades by default, or trades for a specific date. Use in postmarket to review what happened, compute win rates, and attribute signals. Each trade includes entry/exit prices, P&L, signal sources, gamma_regime, and regime at entry.",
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
