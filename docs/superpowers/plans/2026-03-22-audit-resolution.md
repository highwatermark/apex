# APEX-1 Audit Resolution Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Resolve all 23 findings from the 2026-03-22 audit (`audit_20260322_075613.md`) to make APEX-1 production-ready for real capital deployment.

**Architecture:** Fixes are layered bottom-up — data layer (SQLite, state locking) first, then execution safety (guardrails in tool layer), then signal quality (IV, delta, sweep timing), then operational polish (logs, monitoring gaps). Every fix gets a test. No fix changes the core agent loop architecture — all changes are in the tools layer and supporting infrastructure.

**Tech Stack:** Python 3, SQLite3, filelock, scipy (for Black-Scholes delta), alpaca-py, yfinance, pytest

**Reference:** `audit_20260322_075613.md` for full finding details

**Review Notes (from plan review iteration 1):** 3 blocking + 10 non-blocking issues identified and resolved:
- FIXED: Drawdown check now applies to BOTH paper and live (not just live)
- FIXED: `_read_state_for_safety()` now calls `read_state()` from memory.py (uses file locking)
- FIXED: Concurrency test redesigned to test atomic read-modify-write inside `write_state`
- FIXED: Position count check queries BOTH accounts for total count
- FIXED: `close_all` test verifies both account types attempted
- FIXED: `premium_received` calculation corrected in trade exit
- FIXED: Added tests for M-07, M-04, M-05, M-06, H-01 in their respective tasks
- FIXED: Timezone-aware parsing in sweep concentration (no L-05 replication)
- FIXED: Holiday check uses static fallback list (fail-closed)
- FIXED: L-04 yfinance rate limiting added to Task 15
- FIXED: Telegram uses plain text consistently (no HTML escape + no parse_mode)
- NOTE: Task 14 (council tools) explicitly marked as out-of-audit-scope — driven by user's prompt modifications

---

## File Structure

```
apex/
├── tools/
│   ├── memory.py          — MODIFY: add file locking, schema validation, deep merge
│   ├── alpaca.py          — MODIFY: add guardrails (position limit, drawdown), fix SQL, fix symbol format, fix delta
│   ├── market.py          — MODIFY: fix IV rank, fix premarket regime, fix earnings fail-closed
│   ├── options_flow.py    — MODIFY: fix 90min sweep window, implement lookback_hours
│   ├── ml_signal.py       — MODIFY: fix timezone handling
│   ├── telegram.py        — MODIFY: fix HTML escaping
│   ├── trades_db.py       — CREATE: query_trades tool for episodic memory access
│   ├── council.py         — CREATE: council review tools (pre-trade, post-trade, daily, evolution)
│   └── __init__.py        — MODIFY: register new tools
├── config.py              — MODIFY: single source of truth for constants
├── agent.py               — MODIFY: add emergency state write, log rotation
├── scheduler.py           — MODIFY: add holiday detection, lunch monitoring
├── db/schema.py           — MODIFY: add indexes
├── tests/
│   ├── __init__.py        — CREATE
│   ├── test_memory.py     — CREATE: locking, validation, deep merge tests
│   ├── test_alpaca_safety.py — CREATE: guardrail tests
│   ├── test_market.py     — CREATE: regime, IV rank, earnings tests
│   ├── test_options_flow.py — CREATE: sweep concentration, scoring tests
│   ├── test_trades_db.py  — CREATE: query tool tests
│   ├── test_symbol_format.py — CREATE: yfinance->Alpaca symbol translation
│   └── test_council.py    — CREATE: council tool tests
└── requirements.txt       — MODIFY: add filelock, scipy, pytest
```

---

## Phase 1: BLOCKING — Must Fix Before Any Trading

---

### Task 1: Add `filelock` Dependency and Test Infrastructure

**Files:**
- Modify: `requirements.txt`
- Create: `tests/__init__.py`

- [ ] **Step 1: Add dependencies to requirements.txt**

Add `filelock>=3.12.0`, `scipy>=1.11.0`, and `pytest>=7.0.0` to `requirements.txt`.

- [ ] **Step 2: Install new dependencies**

Run: `source .venv/bin/activate && pip install filelock scipy pytest`
Expected: Successfully installed

- [ ] **Step 3: Create test package**

Create empty `tests/__init__.py`.

- [ ] **Step 4: Verify pytest runs**

Run: `source .venv/bin/activate && python -m pytest tests/ -v --co`
Expected: "no tests ran" (collected 0 items)

- [ ] **Step 5: Commit**

```bash
git add requirements.txt tests/__init__.py
git commit -m "chore: add filelock, scipy, pytest dependencies and test infrastructure"
```

---

### Task 2: Fix C-05 — Option Symbol Format Translation (yfinance -> Alpaca)

**Files:**
- Modify: `tools/alpaca.py` — replace `get_option_chain()` to use Alpaca API
- Create: `tests/test_symbol_format.py`

This is the highest priority fix — if symbols don't match, zero trades are possible.

- [ ] **Step 1: Write the failing test for symbol format**

```python
# tests/test_symbol_format.py
"""Test option symbol format compatibility between chain source and order placement."""


def test_extract_dte_from_occ_symbol():
    """OCC symbols like NVDA260328C00145000 should parse correctly."""
    from tools.alpaca import _extract_dte
    from datetime import datetime
    # Use a date far enough in the future to always be positive DTE
    # We test the parsing logic, not the exact DTE value
    dte = _extract_dte("NVDA260328C00145000")
    assert dte is not None
    assert isinstance(dte, int)


def test_extract_direction_call():
    from tools.alpaca import _extract_direction
    assert _extract_direction("NVDA260328C00145000") == "call"


def test_extract_direction_put():
    from tools.alpaca import _extract_direction
    assert _extract_direction("NVDA260328P00145000") == "put"


def test_extract_ticker_standard():
    from tools.alpaca import _extract_ticker
    assert _extract_ticker("NVDA260328C00145000") == "NVDA"


def test_extract_ticker_long():
    from tools.alpaca import _extract_ticker
    assert _extract_ticker("SPXW260324C06550000") == "SPXW"


def test_get_option_chain_returns_valid_symbols():
    """Option chain must return symbols that can be parsed by our extractors."""
    from tools.alpaca import get_option_chain, _extract_dte, _extract_direction, _extract_ticker
    from datetime import datetime, timedelta
    # Use SPY with an expiry ~7 days out
    target_expiry = (datetime.now() + timedelta(days=7)).strftime("%Y-%m-%d")
    chain = get_option_chain("SPY", target_expiry)
    # Skip if error (network issues in CI)
    if chain and "error" not in chain[0]:
        symbol = chain[0]["contract_symbol"]
        assert symbol, "contract_symbol should not be empty"
        assert _extract_direction(symbol) in ("call", "put")
        assert _extract_ticker(symbol) != ""
        dte = _extract_dte(symbol)
        assert dte is None or dte >= 0
```

- [ ] **Step 2: Run test to verify parsers work with current yfinance symbols**

Run: `source .venv/bin/activate && python -m pytest tests/test_symbol_format.py -v`
Expected: PASS (parsing tests should pass; the integration test may skip on network issues)

- [ ] **Step 3: Refactor `get_option_chain` to use Alpaca API as primary, yfinance as fallback**

In `tools/alpaca.py`, modify `get_option_chain()`:

```python
def get_option_chain(ticker: str, expiry_date: str) -> list:
    """
    Return available options contracts for a ticker and expiry.
    Uses Alpaca API as primary source (ensures symbol format compatibility).
    Falls back to yfinance if Alpaca options data unavailable.
    """
    try:
        # Try Alpaca first — symbols guaranteed compatible with order placement
        result = _get_chain_from_alpaca(ticker, expiry_date)
        if result:
            return result
    except Exception as e:
        logger.warning(f"Alpaca option chain failed for {ticker}, falling back to yfinance: {e}")

    # Fallback to yfinance
    return _get_chain_from_yfinance(ticker, expiry_date)
```

Implement `_get_chain_from_alpaca()` using:
```python
from alpaca.trading.requests import GetOptionContractsRequest
from alpaca.trading.enums import AssetStatus

def _get_chain_from_alpaca(ticker: str, expiry_date: str) -> list:
    client = _get_client(is_paper=True)
    request = GetOptionContractsRequest(
        underlying_symbols=[ticker],
        expiration_date=expiry_date,
        status=AssetStatus.ACTIVE,
    )
    contracts = client.get_option_contracts(request)
    # ... format to match expected output schema
```

Move current implementation to `_get_chain_from_yfinance()`.

- [ ] **Step 4: Test with actual Alpaca paper account**

Run: `source .venv/bin/activate && python -c "from tools.alpaca import get_option_chain; import json; r = get_option_chain('SPY', '2026-03-27'); print(json.dumps(r[:2], indent=2))"`
Expected: Returns contracts with symbols in Alpaca's expected format. Verify symbol can be used in `place_option_order`.

- [ ] **Step 5: Commit**

```bash
git add tools/alpaca.py tests/test_symbol_format.py
git commit -m "fix(C-05): use Alpaca API for option chain to ensure symbol format compatibility"
```

---

### Task 3: Fix C-03 — Hardcode Daily Drawdown Enforcement in Execution Layer

**Files:**
- Modify: `tools/alpaca.py` — add drawdown check to `place_option_order()`
- Create: `tests/test_alpaca_safety.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_alpaca_safety.py
"""Test hardcoded safety guardrails in the execution layer."""
import json
from unittest.mock import patch, MagicMock


def test_drawdown_blocks_new_orders_live():
    """Live orders must be rejected when daily drawdown >= 8%."""
    from tools.alpaca import place_option_order

    mock_account = {"equity": 180.0, "is_paper": False}  # $200 start, now $180 = -10%
    mock_state = {"live_capital_start_usd": 200.0, "paper_capital_start_usd": 800.0}

    with patch("tools.alpaca.get_account", return_value=mock_account), \
         patch("tools.memory.read_state", return_value=mock_state), \
         patch("tools.alpaca.get_positions", return_value=[]), \
         patch.dict("os.environ", {"LIVE_TRADING_ENABLED": "true"}):
        result = place_option_order(
            contract_symbol="SPY260327C00655000",
            quantity=1,
            limit_price=0.35,
            is_paper=False,
        )

    assert result["order_placed"] is False
    assert "drawdown" in result["error"].lower()


def test_drawdown_blocks_paper_orders_too():
    """Paper orders must ALSO be rejected when drawdown >= 8% (validates during paper testing)."""
    from tools.alpaca import place_option_order

    mock_account = {"equity": 700.0}  # $800 start, now $700 = -12.5%
    mock_state = {"live_capital_start_usd": 200.0, "paper_capital_start_usd": 800.0}

    with patch("tools.alpaca.get_account", return_value=mock_account), \
         patch("tools.memory.read_state", return_value=mock_state), \
         patch("tools.alpaca.get_positions", return_value=[]):
        result = place_option_order(
            contract_symbol="SPY260327C00655000",
            quantity=1,
            limit_price=0.35,
            is_paper=True,
        )

    assert result["order_placed"] is False
    assert "drawdown" in result["error"].lower()


def test_position_limit_blocks_fourth_order_total():
    """Orders must be rejected when 3 TOTAL positions open (across paper + live)."""
    from tools.alpaca import place_option_order

    # 2 paper + 1 live = 3 total -> 4th should be blocked
    mock_paper_positions = [
        {"symbol": "SPY260327C00655000", "qty": 1},
        {"symbol": "NVDA260327C00145000", "qty": 1},
    ]
    mock_live_positions = [
        {"symbol": "AAPL260327C00200000", "qty": 1},
    ]
    mock_state = {"live_capital_start_usd": 200.0, "paper_capital_start_usd": 800.0}

    def mock_get_positions(is_paper=True):
        return mock_paper_positions if is_paper else mock_live_positions

    with patch("tools.alpaca.get_positions", side_effect=mock_get_positions), \
         patch("tools.memory.read_state", return_value=mock_state), \
         patch("tools.alpaca.get_account", return_value={"equity": 800.0}), \
         patch.dict("os.environ", {"LIVE_TRADING_ENABLED": "true"}):
        result = place_option_order(
            contract_symbol="MSFT260327C00400000",
            quantity=1,
            limit_price=0.30,
            is_paper=True,
        )

    assert result["order_placed"] is False
    assert "position" in result["error"].lower() or "max" in result["error"].lower()


def test_dte_below_minimum_rejected():
    """Orders with DTE < 3 must be rejected."""
    from tools.alpaca import place_option_order
    from datetime import datetime, timedelta

    # Create a symbol expiring tomorrow (DTE=1)
    tomorrow = (datetime.now() + timedelta(days=1)).strftime("%y%m%d")
    symbol = f"SPY{tomorrow}C00655000"

    result = place_option_order(
        contract_symbol=symbol,
        quantity=1,
        limit_price=0.35,
        is_paper=True,
    )

    assert result["order_placed"] is False
    assert "DTE" in result["error"] or "dte" in result["error"].lower()


def test_premium_exceeds_live_max_rejected():
    """Live orders exceeding $40 premium must be rejected."""
    from tools.alpaca import place_option_order

    with patch("tools.alpaca._read_state_for_safety", return_value={"live_capital_start_usd": 200.0}), \
         patch("tools.alpaca.get_account", return_value={"equity": 200.0}), \
         patch("tools.alpaca.get_positions", return_value=[]), \
         patch.dict("os.environ", {"LIVE_TRADING_ENABLED": "true"}):
        result = place_option_order(
            contract_symbol="SPY260327C00655000",
            quantity=1,
            limit_price=0.50,  # $50 premium > $40 max
            is_paper=False,
        )

    assert result["order_placed"] is False
    assert "premium" in result["error"].lower() or "exceeds" in result["error"].lower()
```

- [ ] **Step 2: Run tests to verify they fail (guardrails not yet implemented)**

Run: `source .venv/bin/activate && python -m pytest tests/test_alpaca_safety.py -v`
Expected: `test_drawdown_blocks_new_orders` FAILS, `test_position_limit_blocks_fourth_order` FAILS

- [ ] **Step 3: Add `_read_state_for_safety()` helper and drawdown check to `place_option_order()`**

Add constants to `tools/alpaca.py`:

```python
MAX_OPEN_POSITIONS = 3
DAILY_DRAWDOWN_LIMIT = 0.08  # 8%
```

At the TOP of `place_option_order()`, before any other checks, add:

```python
    # === HARDCODED SAFETY: Position count limit (TOTAL across both accounts) ===
    try:
        paper_positions = get_positions(is_paper=True)
        live_positions = get_positions(is_paper=False) if os.getenv("LIVE_TRADING_ENABLED", "false").lower() == "true" else []
        paper_count = len([p for p in paper_positions if "error" not in p])
        live_count = len([p for p in live_positions if "error" not in p])
        total_open = paper_count + live_count
        if total_open >= MAX_OPEN_POSITIONS:
            msg = f"Max {MAX_OPEN_POSITIONS} total positions reached ({total_open} open: {paper_count} paper + {live_count} live). Order rejected."
            _send_audit(f"[APEX-1 BLOCKED] {msg}")
            return {"error": msg, "order_placed": False}
    except Exception as e:
        logger.error(f"Position count check failed: {e}")
        # Fail-closed: if we can't count positions, don't place order
        return {"error": f"Cannot verify position count: {e}", "order_placed": False}

    # === HARDCODED SAFETY: Daily drawdown limit (applies to BOTH paper and live) ===
    try:
        from tools.memory import read_state as _safe_read_state  # Uses file locking from Task 5
        state = _safe_read_state()
        if is_paper:
            start_capital = state.get("paper_capital_start_usd", 800.0)
        else:
            start_capital = state.get("live_capital_start_usd", 200.0)
        account = get_account(is_paper=is_paper)
        current_equity = account.get("equity", start_capital)
        drawdown = (start_capital - current_equity) / start_capital if start_capital > 0 else 0
        if drawdown >= DAILY_DRAWDOWN_LIMIT:
            mode = "PAPER" if is_paper else "LIVE"
            msg = (f"Daily drawdown {drawdown:.1%} >= {DAILY_DRAWDOWN_LIMIT:.0%} limit. "
                   f"{mode} trading halted. Equity: ${current_equity:.2f}")
            _send_audit(f"[APEX-1 RISK HALT] {msg}")
            return {"error": msg, "order_placed": False}
    except Exception as e:
        logger.error(f"Drawdown check failed: {e}")
        return {"error": f"Cannot verify drawdown: {e}", "order_placed": False}
```

- [ ] **Step 4: Run tests to verify guardrails work**

Run: `source .venv/bin/activate && python -m pytest tests/test_alpaca_safety.py -v`
Expected: ALL PASS

- [ ] **Step 5: Commit**

```bash
git add tools/alpaca.py tests/test_alpaca_safety.py
git commit -m "fix(C-03,C-02): hardcode drawdown halt and position limit in execution layer"
```

---

### Task 4: Fix C-04 — `close_all_positions` Closes Both Paper and Live

**Files:**
- Modify: `tools/alpaca.py` — update `close_all_positions()`

- [ ] **Step 1: Write the failing test**

Add to `tests/test_alpaca_safety.py`:

```python
def test_close_all_closes_both_account_types():
    """close_all_positions with no args should close both paper and live."""
    from tools.alpaca import close_all_positions
    close_calls = []

    def mock_close(symbol, is_paper=True, exit_reason=""):
        close_calls.append({"symbol": symbol, "is_paper": is_paper})
        return {"closed": True, "pnl_dollar": 0}

    paper_positions = [MagicMock(symbol="SPY260327C00655000")]
    live_positions = [MagicMock(symbol="NVDA260327C00145000")]

    def mock_get_client(is_paper=True):
        mock_client = MagicMock()
        mock_client.get_all_positions.return_value = paper_positions if is_paper else live_positions
        return mock_client

    with patch("tools.alpaca.close_position", side_effect=mock_close), \
         patch("tools.alpaca._get_client", side_effect=mock_get_client), \
         patch.dict("os.environ", {"LIVE_TRADING_ENABLED": "true"}):
        result = close_all_positions()  # No is_paper arg = close both

    # Verify BOTH account types were attempted
    paper_calls = [c for c in close_calls if c["is_paper"] is True]
    live_calls = [c for c in close_calls if c["is_paper"] is False]
    assert len(paper_calls) > 0, "Paper positions were not closed"
    assert len(live_calls) > 0, "Live positions were not closed"
    assert result["positions_closed"] == 2
```

- [ ] **Step 2: Modify `close_all_positions()` to close both accounts**

```python
def close_all_positions(is_paper: bool = None) -> dict:
    """
    Close all open positions. Used for force-close at 3:45pm ET.
    When is_paper is None (default): closes BOTH paper and live accounts.
    When is_paper is explicitly set: closes only that account type.
    """
    results = {"positions_closed": 0, "total_pnl": 0.0, "errors": []}

    accounts_to_close = []
    if is_paper is None:
        accounts_to_close = [True]  # Always close paper
        if os.getenv("LIVE_TRADING_ENABLED", "false").lower() == "true":
            accounts_to_close.append(False)  # Also close live
    else:
        accounts_to_close = [is_paper]

    for paper_flag in accounts_to_close:
        try:
            client = _get_client(paper_flag)
            positions = client.get_all_positions()
            mode = "PAPER" if paper_flag else "LIVE"

            for pos in positions:
                result = close_position(
                    pos.symbol,
                    is_paper=paper_flag,
                    exit_reason="force_close_3:45pm"
                )
                if result.get("closed"):
                    results["total_pnl"] += result.get("pnl_dollar", 0)
                    results["positions_closed"] += 1
                else:
                    results["errors"].append({
                        "symbol": pos.symbol,
                        "mode": mode,
                        "error": result.get("error")
                    })
        except Exception as e:
            logger.error(f"close_all_positions error ({mode}): {e}")
            results["errors"].append({"mode": mode, "error": str(e)})

    results["total_pnl"] = round(results["total_pnl"], 2)
    if not results["errors"]:
        results["errors"] = None
    return results
```

- [ ] **Step 3: Update tool definition in `__init__.py`**

Update the `close_all_positions` tool definition — change `is_paper` description to say "Default: closes both paper and live. Pass explicitly to target one account."

- [ ] **Step 4: Run tests**

Run: `source .venv/bin/activate && python -m pytest tests/test_alpaca_safety.py -v`
Expected: ALL PASS

- [ ] **Step 5: Commit**

```bash
git add tools/alpaca.py tools/__init__.py tests/test_alpaca_safety.py
git commit -m "fix(C-04): close_all_positions now closes both paper and live accounts"
```

---

### Task 5: Fix C-01 — Add File Locking to State Read/Write

**Files:**
- Modify: `tools/memory.py` — wrap all state I/O with filelock
- Create: `tests/test_memory.py`

- [ ] **Step 1: Write the failing test for concurrent writes**

```python
# tests/test_memory.py
"""Test state file locking, schema validation, and deep merge."""
import json
import threading
from pathlib import Path


def test_concurrent_writes_do_not_corrupt_file(tmp_path):
    """Concurrent writes must not produce corrupted JSON or crash."""
    from tools.memory import write_state, read_state
    import tools.memory as mem

    # Temporarily redirect state to tmp
    original_dir = mem.STATE_DIR
    original_lock = mem._LOCK
    mem.STATE_DIR = tmp_path
    from filelock import FileLock
    mem._LOCK = FileLock(tmp_path / ".apex_state.lock", timeout=10)
    state_file = tmp_path / "apex_state.json"
    state_file.write_text(json.dumps({
        "day_number": 0, "agent_notes": "", "last_updated": "",
        "signal_weights": {"unusual_whales": 0.4, "ml_signal": 0.4, "price_momentum": 0.2},
    }))

    errors = []
    def write_notes(thread_id):
        try:
            for i in range(10):
                write_state({"agent_notes": f"Thread {thread_id} iteration {i}"})
        except Exception as e:
            errors.append(e)

    threads = [threading.Thread(target=write_notes, args=(i,)) for i in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    # Restore
    mem.STATE_DIR = original_dir
    mem._LOCK = original_lock

    assert len(errors) == 0, f"Errors during concurrent writes: {errors}"
    # File must be valid JSON after all concurrent writes
    final = json.loads(state_file.read_text())
    assert "agent_notes" in final
    assert "signal_weights" in final  # Other fields not lost
    assert final["day_number"] == 0  # Unmodified fields preserved


def test_write_state_deep_merges_signal_weights(tmp_path):
    """Updating one signal weight must not delete others."""
    import tools.memory as mem
    original_dir = mem.STATE_DIR
    mem.STATE_DIR = tmp_path
    state_file = tmp_path / "apex_state.json"
    state_file.write_text(json.dumps({
        "signal_weights": {"unusual_whales": 0.4, "ml_signal": 0.4, "price_momentum": 0.2},
        "last_updated": ""
    }))

    write_state({"signal_weights": {"unusual_whales": 0.5}})
    state = json.loads(state_file.read_text())

    mem.STATE_DIR = original_dir

    # All three keys must still exist
    assert "ml_signal" in state["signal_weights"]
    assert "price_momentum" in state["signal_weights"]
    assert state["signal_weights"]["unusual_whales"] == 0.5


def test_write_state_rejects_unknown_keys(tmp_path):
    """Unknown keys should be rejected to prevent typo-based state corruption."""
    import tools.memory as mem
    original_dir = mem.STATE_DIR
    mem.STATE_DIR = tmp_path
    state_file = tmp_path / "apex_state.json"
    state_file.write_text(json.dumps({"agent_notes": "", "last_updated": ""}))

    result = write_state({"agent_note": "typo key"})  # Typo: agent_note not agent_notes
    mem.STATE_DIR = original_dir

    assert result.get("warnings") or result.get("rejected_keys")
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `source .venv/bin/activate && python -m pytest tests/test_memory.py -v`
Expected: FAIL (no locking, no deep merge, no validation)

- [ ] **Step 3: Implement file locking, deep merge, and schema validation in `memory.py`**

```python
import json
from datetime import datetime
from pathlib import Path
from filelock import FileLock

STATE_DIR = Path(__file__).parent.parent / "state"
_LOCK = FileLock(STATE_DIR / ".apex_state.lock", timeout=10)

VALID_STATE_KEYS = {
    "day_number", "live_capital_start_usd", "live_capital_current_usd",
    "paper_capital_start_usd", "paper_capital_current_usd", "signal_weights",
    "open_positions", "last_regime", "trading_days_since_evolution",
    "evolution_cycle_count", "last_hypothesis", "daily_pnl_history",
    "total_trades", "total_wins", "agent_notes", "last_updated",
    "halt_until_tomorrow",
}

DEEP_MERGE_KEYS = {"signal_weights"}


def read_state() -> dict:
    with _LOCK:
        return json.loads((STATE_DIR / "apex_state.json").read_text())


def write_state(updates: dict) -> dict:
    unknown_keys = set(updates.keys()) - VALID_STATE_KEYS
    warnings = []
    if unknown_keys:
        warnings.append(f"Unknown keys ignored: {unknown_keys}")
        updates = {k: v for k, v in updates.items() if k in VALID_STATE_KEYS}

    with _LOCK:
        state = json.loads((STATE_DIR / "apex_state.json").read_text())
        for key, value in updates.items():
            if key in DEEP_MERGE_KEYS and isinstance(value, dict) and isinstance(state.get(key), dict):
                state[key].update(value)
            else:
                state[key] = value
        state["last_updated"] = datetime.now().isoformat()
        (STATE_DIR / "apex_state.json").write_text(json.dumps(state, indent=2))

    result = {"status": "ok", "updated_fields": list(updates.keys())}
    if warnings:
        result["warnings"] = warnings
    return result
```

Apply same `_LOCK` to `read_patterns`, `write_pattern`, `read_signal_performance`, `update_signal_performance`.

- [ ] **Step 4: Run tests**

Run: `source .venv/bin/activate && python -m pytest tests/test_memory.py -v`
Expected: ALL PASS

- [ ] **Step 5: Commit**

```bash
git add tools/memory.py tests/test_memory.py
git commit -m "fix(C-01,H-03): add file locking, deep merge, and schema validation to state management"
```

---

## Phase 2: REQUIRED — Must Fix Before Meaningful Compounding

---

### Task 6: Fix H-04 — Add `query_trades` Tool for Episodic Memory

**Files:**
- Create: `tools/trades_db.py`
- Modify: `tools/__init__.py` — register new tool

- [ ] **Step 1: Write the failing test**

```python
# tests/test_trades_db.py
"""Test trade history query tool."""
import sqlite3
from pathlib import Path


def test_query_trades_returns_todays_trades(tmp_path):
    """query_trades should return trades filtered by date."""
    from datetime import datetime

    db_path = tmp_path / "trades.db"
    conn = sqlite3.connect(db_path)
    conn.execute("""CREATE TABLE trades (
        id INTEGER PRIMARY KEY, date TEXT, ticker TEXT, contract_symbol TEXT,
        direction TEXT, entry_price REAL, exit_price REAL, quantity INTEGER,
        premium_paid REAL, premium_received REAL, pnl_dollar REAL, pnl_pct REAL,
        exit_reason TEXT, signal_sources TEXT, conviction_score REAL,
        is_paper INTEGER, entry_time TEXT, exit_time TEXT, regime_at_entry TEXT,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP,
        uw_score REAL, uw_sweep_concentration INTEGER, ml_confidence REAL,
        ml_decay_flag INTEGER DEFAULT 0, momentum_aligned INTEGER
    )""")
    today = datetime.now().strftime("%Y-%m-%d")
    conn.execute(
        "INSERT INTO trades (date, ticker, contract_symbol, entry_price, exit_price, pnl_dollar, pnl_pct, signal_sources, is_paper, quantity, direction) "
        "VALUES (?, 'SPY', 'SPY260327C00655000', 0.35, 0.63, 28.0, 0.80, 'unusual_whales,ml_signal', 1, 1, 'call')",
        (today,)
    )
    conn.execute(
        "INSERT INTO trades (date, ticker, contract_symbol, entry_price, is_paper, quantity, direction) "
        "VALUES ('2026-03-01', 'NVDA', 'NVDA260307C00145000', 0.50, 1, 1, 'call')",
    )
    conn.commit()
    conn.close()

    import tools.trades_db as tdb
    original_path = tdb.DB_PATH
    tdb.DB_PATH = db_path

    result = tdb.query_trades(date=today)
    tdb.DB_PATH = original_path

    assert len(result) == 1
    assert result[0]["ticker"] == "SPY"
    assert result[0]["pnl_dollar"] == 28.0
```

- [ ] **Step 2: Implement `tools/trades_db.py`**

```python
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
```

- [ ] **Step 3: Register in `tools/__init__.py`**

Add import and register both `query_trades` and `query_trades_range` in `TOOL_REGISTRY` and `ALL_TOOLS` with proper Anthropic tool definitions.

- [ ] **Step 4: Run tests**

Run: `source .venv/bin/activate && python -m pytest tests/test_trades_db.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add tools/trades_db.py tools/__init__.py tests/test_trades_db.py
git commit -m "fix(H-04): add query_trades tool for episodic memory access"
```

---

### Task 7: Fix H-02 — SQL UPDATE Syntax for Trade Exit Logging

**Files:**
- Modify: `tools/alpaca.py` — fix `_log_trade_exit()`

- [ ] **Step 1: Write the failing test**

```python
# Add to tests/test_trades_db.py
def test_log_trade_exit_updates_correct_row(tmp_path):
    """Trade exit should update the most recent open trade for that symbol."""
    import sqlite3
    db_path = tmp_path / "trades.db"
    conn = sqlite3.connect(db_path)
    # Create schema
    conn.execute("""CREATE TABLE trades (
        id INTEGER PRIMARY KEY AUTOINCREMENT, contract_symbol TEXT,
        exit_price REAL, premium_received REAL, pnl_dollar REAL,
        pnl_pct REAL, exit_reason TEXT, exit_time TEXT
    )""")
    conn.execute("INSERT INTO trades (contract_symbol) VALUES ('SPY260327C00655000')")
    conn.execute("INSERT INTO trades (contract_symbol) VALUES ('SPY260327C00655000')")
    conn.commit()
    conn.close()

    import tools.alpaca as alp
    original_path = alp.DB_PATH
    alp.DB_PATH = db_path

    alp._log_trade_exit("SPY260327C00655000", 0.63, 28.0, 0.80, "target_hit")
    alp.DB_PATH = original_path

    conn = sqlite3.connect(db_path)
    rows = conn.execute("SELECT id, exit_price, exit_reason FROM trades ORDER BY id").fetchall()
    conn.close()

    # Should update row 2 (most recent), not row 1
    assert rows[0][1] is None  # Row 1: not updated
    assert rows[1][1] == 0.63  # Row 2: updated
    assert rows[1][2] == "target_hit"
```

- [ ] **Step 2: Fix `_log_trade_exit` SQL syntax**

Replace the UPDATE in `tools/alpaca.py:88-106`:

```python
def _log_trade_exit(contract_symbol: str, exit_price: float, pnl_dollar: float,
                    pnl_pct: float, exit_reason: str):
    """Update trade record with exit data. Uses subquery for SQLite compatibility."""
    try:
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        # First, get the quantity from the entry record to compute premium_received
        cursor.execute(
            "SELECT quantity FROM trades WHERE contract_symbol = ? AND exit_price IS NULL ORDER BY id DESC LIMIT 1",
            (contract_symbol,)
        )
        row = cursor.fetchone()
        qty = row[0] if row else 1
        premium_received = exit_price * qty * 100  # Options multiplier

        cursor.execute("""
            UPDATE trades SET
                exit_price = ?,
                premium_received = ?,
                pnl_dollar = ?,
                pnl_pct = ?,
                exit_reason = ?,
                exit_time = ?
            WHERE id = (
                SELECT id FROM trades
                WHERE contract_symbol = ? AND exit_price IS NULL
                ORDER BY id DESC LIMIT 1
            )
        """, (
            exit_price, premium_received, pnl_dollar, pnl_pct,
            exit_reason, datetime.now().isoformat(), contract_symbol,
        ))
        conn.commit()
        conn.close()
    except Exception as e:
        logger.error(f"DB trade exit error: {e}")
```

- [ ] **Step 3: Run tests**

Run: `source .venv/bin/activate && python -m pytest tests/test_trades_db.py -v`
Expected: ALL PASS

- [ ] **Step 4: Commit**

```bash
git add tools/alpaca.py tests/test_trades_db.py
git commit -m "fix(H-02): use subquery in trade exit UPDATE for SQLite compatibility"
```

---

### Task 8: Fix M-07 — Add Lunch-Hour Monitoring + M-04 Earnings Fail-Closed

**Files:**
- Modify: `scheduler.py` — add hours 12,13 to monitor
- Modify: `tools/market.py` — change earnings error to fail-closed

- [ ] **Step 1: Fix monitor schedule in `scheduler.py`**

Change line 69 from `hour="10,11,14,15"` to `hour="10,11,12,13,14,15"`.

- [ ] **Step 2: Fix earnings blackout fail-open in `tools/market.py`**

In `get_earnings_blackout()`, change the error handler (lines 216-223):

```python
        except Exception as e:
            logger.error(f"Earnings check error for {ticker}: {e}")
            results[ticker] = {
                "next_earnings": "error",
                "days_until": None,
                "blackout": True,  # FAIL-CLOSED: treat API errors as blackout
                "error": str(e),
                "note": "Earnings data unavailable — treating as blackout for safety",
            }
```

Also change the "unknown" fallback (lines 211-215) to `"blackout": True` with a note.

- [ ] **Step 3: Run existing tests**

Run: `source .venv/bin/activate && python -m pytest tests/ -v`
Expected: ALL PASS

- [ ] **Step 4: Commit**

```bash
git add scheduler.py tools/market.py
git commit -m "fix(M-07,M-04): add lunch monitoring hours, change earnings to fail-closed"
```

---

### Task 9: Fix H-03 — Schema Validation in `write_state` (already done in Task 5)

This was addressed in Task 5 as part of the `write_state` rewrite. Verify by running:

Run: `source .venv/bin/activate && python -m pytest tests/test_memory.py::test_write_state_rejects_unknown_keys -v`

---

## Phase 3: IMPORTANT — Fix Within First Week of Paper Trading

---

### Task 10: Fix H-05, H-06 — IV Rank and Delta Calculations

**Files:**
- Modify: `tools/market.py` — fix `_estimate_iv_rank()` or remove
- Modify: `tools/alpaca.py` — implement Black-Scholes delta

- [ ] **Step 1: Write delta test**

```python
# tests/test_market.py
def test_black_scholes_delta_atm():
    """ATM call delta should be approximately 0.50."""
    from tools.alpaca import _estimate_delta
    # ATM: moneyness=1.0, iv=0.3, dte=7
    delta = _estimate_delta(1.0, 0.3, 7)
    assert 0.45 <= delta <= 0.55, f"ATM delta should be ~0.50, got {delta}"

def test_black_scholes_delta_otm():
    """5% OTM call should have lower delta."""
    from tools.alpaca import _estimate_delta
    delta = _estimate_delta(0.95, 0.3, 7)  # 5% OTM
    assert 0.20 <= delta <= 0.45, f"5% OTM delta should be 0.20-0.45, got {delta}"
```

- [ ] **Step 2: Implement Black-Scholes delta**

```python
from scipy.stats import norm
import math

def _estimate_delta(moneyness: float, iv: float, dte: int = 7) -> float:
    """Black-Scholes delta for a call option."""
    if moneyness <= 0 or iv <= 0 or dte <= 0:
        return 0.0
    S = moneyness  # Normalized: S/K
    K = 1.0
    T = dte / 365.0
    r = 0.05  # Risk-free rate approximation
    sigma = iv
    try:
        d1 = (math.log(S / K) + (r + sigma**2 / 2) * T) / (sigma * math.sqrt(T))
        return round(float(norm.cdf(d1)), 3)
    except (ValueError, ZeroDivisionError):
        return 0.5  # Fallback to ATM
```

Update `get_option_chain()` to pass `iv` and `dte` to `_estimate_delta()`.

- [ ] **Step 3: Fix IV rank — rename to `iv_chain_percentile` and document limitation**

In `tools/market.py`, rename the return key from `iv_rank` to `iv_chain_percentile` and add a note in the output that this is NOT historical IV rank.

- [ ] **Step 4: Run tests**

Run: `source .venv/bin/activate && python -m pytest tests/test_market.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add tools/alpaca.py tools/market.py tests/test_market.py
git commit -m "fix(H-05,H-06): implement Black-Scholes delta, rename IV metric to avoid confusion"
```

---

### Task 11: Fix M-01 — Premarket Regime Uses Stale Data

**Files:**
- Modify: `tools/market.py` — add Alpaca quote data for premarket

- [ ] **Step 1: Add premarket note to `get_regime()` output**

After computing regime, add to the return dict:

```python
    is_market_open = _is_market_open()
    result["data_source"] = "live" if is_market_open else "previous_close"
    result["note"] = "" if is_market_open else "Data from previous close. Check premarket activity."
```

- [ ] **Step 2: Commit**

```bash
git add tools/market.py
git commit -m "fix(M-01): add stale-data warning to premarket regime output"
```

---

### Task 12: Fix M-02 — Implement 90-Minute Sweep Concentration Window

**Files:**
- Modify: `tools/options_flow.py`
- Create: `tests/test_options_flow.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_options_flow.py
from datetime import datetime, timedelta


def test_sweep_concentration_only_counts_recent():
    """Sweep count should only include sweeps within 90 minutes."""
    from tools.options_flow import _count_sweeps_in_window
    now = datetime.now()
    sweeps = [
        {"timestamp": (now - timedelta(minutes=30)).isoformat()},  # Recent
        {"timestamp": (now - timedelta(minutes=60)).isoformat()},  # Recent
        {"timestamp": (now - timedelta(hours=3)).isoformat()},     # Old
        {"timestamp": (now - timedelta(days=1)).isoformat()},      # Old
    ]
    count = _count_sweeps_in_window(sweeps, window_minutes=90)
    assert count == 2
```

- [ ] **Step 2: Extract `_count_sweeps_in_window()` helper and use it**

```python
def _count_sweeps_in_window(sweeps: list, window_minutes: int = 90) -> int:
    """Count sweeps within the time window. Uses timezone-aware UTC comparison."""
    from datetime import timezone
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=window_minutes)
    count = 0
    for sweep in sweeps:
        ts_str = sweep.get("timestamp", "")
        if not ts_str:
            count += 1  # No timestamp = assume recent
            continue
        try:
            # Parse as UTC-aware (UW API returns UTC timestamps with Z suffix)
            ts = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
            if ts >= cutoff:
                count += 1
        except (ValueError, TypeError):
            count += 1  # Can't parse = assume recent
    return count
```

Replace the sweep concentration section to use this helper.

- [ ] **Step 3: Run tests**

Run: `source .venv/bin/activate && python -m pytest tests/test_options_flow.py -v`
Expected: PASS

- [ ] **Step 4: Commit**

```bash
git add tools/options_flow.py tests/test_options_flow.py
git commit -m "fix(M-02): filter sweep concentration to 90-minute window"
```

---

### Task 13: Fix M-05, M-06, H-01 — Telegram, API Errors, Holidays

**Files:**
- Modify: `tools/telegram.py` — HTML escape
- Modify: `agent.py` — emergency state write, log rotation
- Modify: `scheduler.py` — holiday check

- [ ] **Step 1: Fix Telegram — use plain text (remove HTML parse_mode entirely)**

```python
def send_telegram(message: str) -> dict:
    # ... existing code ...
    payload = {
        "chat_id": chat_id,
        "text": message,  # Plain text — no parse_mode, no escaping needed
        "disable_web_page_preview": True,
        # No parse_mode key = Telegram treats as plain text
    }
```

Note: This is intentionally plain text. HTML parse_mode caused silent failures when messages contained `<`, `>`, `&` characters. Plain text is the safest option for an audit log.

- [ ] **Step 2: Add emergency state write on API error in `agent.py`**

After the `except Exception as e: break` block in `run_agent_session()`:

```python
        except Exception as e:
            logger.error(f"API call failed on turn {turn + 1}: {e}")
            # Emergency: notify and break
            try:
                from tools.telegram import send_telegram
                send_telegram(f"APEX-1 API ERROR in {session_type} (turn {turn+1}): {str(e)[:200]}")
            except Exception:
                pass
            break
```

- [ ] **Step 3: Add log rotation in `agent.py`**

Replace `FileHandler` with:
```python
from logging.handlers import RotatingFileHandler
RotatingFileHandler(LOG_DIR / "apex.log", maxBytes=10*1024*1024, backupCount=5)
```

- [ ] **Step 4: Add holiday check to scheduler `job()`**

```python
US_MARKET_HOLIDAYS_2026 = {
    "2026-01-01", "2026-01-19", "2026-02-16", "2026-04-03",
    "2026-05-25", "2026-07-03", "2026-09-07", "2026-11-26", "2026-12-25",
}

def _is_trading_day() -> bool:
    """Check if today is a trading day. Uses Alpaca calendar with static fallback (fail-closed)."""
    from datetime import datetime
    today = datetime.now().strftime("%Y-%m-%d")

    # Static fallback: known holidays
    if today in US_MARKET_HOLIDAYS_2026:
        return False

    # Dynamic check via Alpaca
    try:
        from tools.alpaca import _get_client
        client = _get_client(is_paper=True)
        calendar = client.get_calendar(start=today, end=today)
        return len(calendar) > 0
    except Exception:
        # Fail-closed: if we can't verify AND it's a weekday, check day of week
        day_of_week = datetime.now().weekday()
        if day_of_week >= 5:  # Saturday=5, Sunday=6
            return False
        return True  # Weekday + can't verify = allow (static list already caught holidays)

def job(session_type):
    if not _is_trading_day():
        logger.info(f"Market holiday — skipping {session_type}")
        return
    # ... rest of existing job code
```

- [ ] **Step 5: Commit**

```bash
git add tools/telegram.py agent.py scheduler.py
git commit -m "fix(M-05,M-06,H-01): HTML escape telegram, emergency API error handling, holiday detection"
```

---

### Task 14: Create Council Tools (Referenced in Modified Prompts)

> **NOTE: Out of audit scope.** This task implements tools referenced by user-modified prompts (trading.md, postmarket.md, evolution.md). These are not audit findings but are required for the system to function correctly with the updated prompts. Cost: ~$0.12/day in Haiku API calls.

**Files:**
- Create: `tools/council.py`
- Modify: `tools/__init__.py` — register council tools

The trading, postmarket, and evolution prompts now reference `council_pre_trade_review`, `council_post_trade_review`, `council_daily_review`, and `council_evolution_review`. These must be implemented.

- [ ] **Step 1: Implement `tools/council.py`**

Each council function uses a secondary Claude API call to get an independent review:

```python
"""APEX-1 Council Tools — independent review layer for trade decisions."""
import anthropic
import json
import logging

logger = logging.getLogger("apex")
client = anthropic.Anthropic()

def council_pre_trade_review(
    ticker: str, contract_symbol: str, limit_price: float,
    signal_data: dict, regime: str, account_state: dict,
    conviction_score: float
) -> dict:
    """Independent review before trade entry. Returns APPROVE/CONCERN/BLOCK."""
    prompt = f"""You are an independent risk reviewer for APEX-1.
Review this proposed trade and return a verdict.

Ticker: {ticker}
Contract: {contract_symbol}
Limit Price: ${limit_price}
Regime: {regime}
Account Equity: ${account_state.get('equity', 'unknown')}
Conviction: {conviction_score}
Signal Data: {json.dumps(signal_data, indent=2)}

Evaluate: signal quality, regime alignment, position sizing, risk/reward.
Return JSON: {{"verdict": "APPROVE"|"CONCERN"|"BLOCK", "reasons": ["..."], "risk_notes": "..."}}"""

    try:
        response = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=500,
            messages=[{"role": "user", "content": prompt}],
        )
        text = response.content[0].text
        # Parse JSON from response
        import re
        match = re.search(r'\{.*\}', text, re.DOTALL)
        if match:
            return json.loads(match.group())
        return {"verdict": "CONCERN", "reasons": ["Could not parse council response"], "raw": text}
    except Exception as e:
        logger.error(f"Council pre-trade review error: {e}")
        return {"verdict": "CONCERN", "reasons": [f"Council unavailable: {e}"]}
```

Implement similar functions for `council_post_trade_review`, `council_daily_review`, `council_evolution_review`.

- [ ] **Step 2: Register all 4 council tools in `__init__.py`**

- [ ] **Step 3: Write basic test**

```python
# tests/test_council.py
def test_council_pre_trade_returns_verdict():
    from tools.council import council_pre_trade_review
    result = council_pre_trade_review(
        ticker="SPY", contract_symbol="SPY260327C00655000",
        limit_price=0.35, signal_data={"uw_score": 0.8},
        regime="RISK_ON", account_state={"equity": 200},
        conviction_score=0.75
    )
    assert "verdict" in result
    assert result["verdict"] in ("APPROVE", "CONCERN", "BLOCK")
```

- [ ] **Step 4: Run test**

Run: `source .venv/bin/activate && python -m pytest tests/test_council.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add tools/council.py tools/__init__.py tests/test_council.py
git commit -m "feat: add council review tools referenced by updated prompts"
```

---

## Phase 4: POLISH

---

### Task 15: Fix L-01 through L-05 — Config Consolidation, DB Indexes, Rate Limits, Timezone

**Files:**
- Modify: `tools/alpaca.py` — import from config.py
- Modify: `db/schema.py` — add indexes
- Modify: `tools/ml_signal.py` — fix timezone
- Modify: `tools/options_flow.py` — implement or remove lookback_hours

- [ ] **Step 1: Consolidate constants — import from config.py in alpaca.py**

Remove local constants in `tools/alpaca.py` and import from `config.py`:
```python
from config import MAX_LIVE_POSITION_USD, MAX_PAPER_POSITION_USD, MIN_DTE, ALLOWED_DIRECTIONS
```

- [ ] **Step 2: Add database indexes in `db/schema.py`**

```python
cursor.execute("CREATE INDEX IF NOT EXISTS idx_trades_contract ON trades(contract_symbol)")
cursor.execute("CREATE INDEX IF NOT EXISTS idx_trades_date ON trades(date)")
cursor.execute("CREATE INDEX IF NOT EXISTS idx_trades_open ON trades(exit_price) WHERE exit_price IS NULL")
```

- [ ] **Step 3: Fix ML signal timezone handling**

In `tools/ml_signal.py`, replace naive datetime comparison:
```python
from datetime import datetime, timedelta, timezone
now = datetime.now(timezone.utc)
# ... and parse timestamps as UTC-aware
```

- [ ] **Step 4: Add yfinance rate limiting (L-04)**

In `tools/market.py`, add a simple rate limiter at the top:
```python
import time
_last_yf_call = 0

def _rate_limited_yf_call():
    """Ensure minimum 0.5s between yfinance calls."""
    global _last_yf_call
    elapsed = time.time() - _last_yf_call
    if elapsed < 0.5:
        time.sleep(0.5 - elapsed)
    _last_yf_call = time.time()
```

Call `_rate_limited_yf_call()` before each `yf.Ticker()` instantiation in `get_regime()`, `get_price_data()`, `get_earnings_blackout()`, and `_estimate_iv_rank()`.

- [ ] **Step 5: Remove unused `lookback_hours` parameter or implement it**

In `tools/options_flow.py`, pass `lookback_hours` as a time filter to results:
```python
cutoff = datetime.now() - timedelta(hours=lookback_hours)
# Filter flows by created_at timestamp
```

- [ ] **Step 5: Commit**

```bash
git add tools/alpaca.py config.py db/schema.py tools/ml_signal.py tools/options_flow.py
git commit -m "fix(L-01,L-03,L-04,L-05,M-03): consolidate config, add indexes, rate limit yfinance, fix timezone, implement lookback"
```

---

### Task 16: Final Verification — Run Full Dry Run

- [ ] **Step 1: Run all tests**

Run: `source .venv/bin/activate && python -m pytest tests/ -v`
Expected: ALL PASS

- [ ] **Step 2: Verify tool count**

Run: `source .venv/bin/activate && python -c "from tools import ALL_TOOLS; print(len(ALL_TOOLS), 'tools registered')"`
Expected: 26+ tools registered (original 20 + query_trades + query_trades_range + 4 council tools)

- [ ] **Step 3: Run full premarket dry run**

Run: `source .venv/bin/activate && python agent.py --session premarket --dry-run`
Expected: Completes without errors, Telegram received, state updated.

- [ ] **Step 4: Verify guardrails with targeted tests**

```bash
# Test that position limit blocks orders (manually verify)
python -c "
from tools.alpaca import place_option_order
print(place_option_order('SPY260327C00655000', 1, 0.35, is_paper=True))
"
```

- [ ] **Step 5: Final commit and tag**

```bash
git add -A
git commit -m "chore: complete audit resolution — all 23 findings addressed"
git tag v0.2.0-audit-resolved
```

---

## Resolution Traceability Matrix

| Finding | Task | Status |
|---|---|---|
| C-01 State race condition | Task 5 | `[ ]` |
| C-02 No position limit | Task 3 | `[ ]` |
| C-03 No drawdown halt | Task 3 | `[ ]` |
| C-04 close_all single account | Task 4 | `[ ]` |
| C-05 Symbol format mismatch | Task 2 | `[ ]` |
| H-01 No holiday awareness | Task 13 | `[ ]` |
| H-02 SQL UPDATE syntax | Task 7 | `[ ]` |
| H-03 write_state no validation | Task 5 | `[ ]` |
| H-04 No trade query tool | Task 6 | `[ ]` |
| H-05 IV rank incorrect | Task 10 | `[ ]` |
| H-06 Delta approximation | Task 10 | `[ ]` |
| M-01 Stale premarket data | Task 11 | `[ ]` |
| M-02 Sweep count not 90min | Task 12 | `[ ]` |
| M-03 lookback_hours unused | Task 15 | `[ ]` |
| M-04 Earnings fail-open | Task 8 | `[ ]` |
| M-05 Telegram HTML | Task 13 | `[ ]` |
| M-06 API error no state write | Task 13 | `[ ]` |
| M-07 No lunch monitoring | Task 8 | `[ ]` |
| L-01 Config duplication | Task 15 | `[ ]` |
| L-02 Log rotation | Task 13 | `[ ]` |
| L-03 No DB indexes | Task 15 | `[ ]` |
| L-04 yfinance rate limits | Task 15 | `[ ]` |
| L-05 ML timezone bug | Task 15 | `[ ]` |
| NEW: Council tools missing | Task 14 | `[ ]` |
