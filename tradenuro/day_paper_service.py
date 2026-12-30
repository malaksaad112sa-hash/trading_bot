"""Continuous live-market-data paper trader. Public endpoints only; never submits orders."""
import json
import math
import os
import signal
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path
from urllib.request import Request, urlopen

from .day_strategy import evaluate_day_setup
from .paper_execution import PaperExecution
from .session_rules import (
    MAX_DAILY_ENTRIES, entry_allowed, session_window_open, pakistan_day
)

SYMBOL = os.getenv("TRADENURO_SYMBOL", "BTCUSDT").upper()
STARTING_CASH = float(os.getenv("TRADENURO_STARTING_CASH", "100"))
RISK_FRACTION = 0.005
DAILY_LOSS_LIMIT = 0.02
MAX_NOTIONAL_FRACTION = 0.25
FEE_RATE = 0.001
SLIPPAGE_RATE = 0.0005
STOP_ATR_MULTIPLE = 2.0
REWARD_RISK = 2.0
POLL_SECONDS = max(10, int(os.getenv("TRADENURO_POLL_SECONDS", "20")))
STATE_PATH = Path(os.getenv("TRADENURO_DAY_STATE_PATH", "tradenuro_day_paper_state.json"))
HEALTH_PATH = Path(os.getenv("TRADENURO_HEALTH_PATH", "tradenuro_health.json"))
KILL_PATH = Path(os.getenv("TRADENURO_KILL_SWITCH_PATH", "tradenuro_paper_kill_switch.json"))
DATA_PROVIDER = os.getenv("TRADENURO_DATA_PROVIDER", "binance").strip().lower()
if DATA_PROVIDER not in {"binance", "kraken"}:
    raise ValueError("TRADENURO_DATA_PROVIDER must be binance or kraken")
if DATA_PROVIDER == "kraken" and SYMBOL != "BTCUSDT":
    raise ValueError("Kraken paper feed is hard-wired to BTC/USDT; SYMBOL must be BTCUSDT")
BASE_URL = "https://api.kraken.com" if DATA_PROVIDER == "kraken" else "https://api.binance.com"

def utc_day(timestamp_ms):
    return datetime.fromtimestamp(timestamp_ms / 1000, timezone.utc).date().isoformat()

def _request_json(path):
    request = Request(BASE_URL + path, headers={"User-Agent": "TradeNuroAI-paper/1.0"})
    with urlopen(request, timeout=15) as response:
        return json.loads(response.read().decode("utf-8"))

def fetch_closed_candles(symbol=SYMBOL, interval="5m", limit=300, now_ms=None):
    """Fetch public OHLCV and discard any candle that has not closed."""
    if DATA_PROVIDER == "kraken" and symbol.upper() != "BTCUSDT":
        raise ValueError("Kraken feed is BTC/USDT only; refusing a mismatched symbol")
    now_ms = int(time.time() * 1000) if now_ms is None else int(now_ms)
    interval_ms = {"5m": 300_000, "15m": 900_000, "1h": 3_600_000}[interval]
    if DATA_PROVIDER == "kraken":
        kraken_interval = {"5m": 5, "15m": 15, "1h": 60}[interval]
        payload = _request_json(f"/0/public/OHLC?pair=XBTUSDT&interval={kraken_interval}")
        if payload.get("error"):
            raise RuntimeError(f"Kraken OHLC error: {payload['error']}")
        result = payload["result"]
        pair_key = next(key for key in result if key != "last")
        rows = result[pair_key]
        return [[int(float(r[0]) * 1000), float(r[1]), float(r[2]),
                 float(r[3]), float(r[4]), float(r[6])]
                for r in rows
                if int(float(r[0]) * 1000) + interval_ms <= now_ms]

    raw = _request_json(f"/api/v3/klines?symbol={symbol}&interval={interval}&limit={limit}")
    return [[int(r[0]), float(r[1]), float(r[2]), float(r[3]), float(r[4]), float(r[5])]
            for r in raw if int(r[0]) + interval_ms <= now_ms]

def fetch_mark_price(symbol=SYMBOL):
    if DATA_PROVIDER == "kraken" and symbol.upper() != "BTCUSDT":
        raise ValueError("Kraken feed is BTC/USDT only; refusing a mismatched symbol")
    if DATA_PROVIDER == "kraken":
        payload = _request_json("/0/public/Ticker?pair=XBTUSDT")
        if payload.get("error"):
            raise RuntimeError(f"Kraken ticker error: {payload['error']}")
        result = payload["result"]
        pair_key = next(iter(result))
        price = float(result[pair_key]["c"][0])
    else:
        payload = _request_json(f"/api/v3/ticker/price?symbol={symbol}")
        price = float(payload["price"])
    if price <= 0:
        raise ValueError("Exchange returned a non-positive mark price")
    return price

def default_state():
    return {
        "schema_version": 2, "symbol": SYMBOL, "cash": STARTING_CASH,
        "execution_engine": PaperExecution(fee_rate=FEE_RATE).to_state(),
        "position": None, "day": None, "day_start_equity": STARTING_CASH,
        "daily_locked": False, "realized_pnl": 0.0, "trade_count": 0,
        "day_entry_count": 0, "first_trade_net_pnl": None,
        "wins": 0, "losses": 0, "last_candle_time": None, "last_event": "STARTED",
        "updated_at": None
    }

def load_state(path=STATE_PATH):
    if not path.exists():
        return default_state()
    with path.open("r", encoding="utf-8") as handle:
        state = json.load(handle)
    required = set(default_state()) - {"execution_engine"}
    if not required.issubset(state) or state.get("schema_version") not in {1, 2}:
        raise ValueError("Paper state file is invalid; refusing to reset account state")
    if state["symbol"] != SYMBOL:
        raise ValueError("Paper state symbol mismatch; refusing to use another account")
    numeric_fields = ("cash", "day_start_equity", "realized_pnl")
    for field in numeric_fields:
        try:
            value = float(state[field])
        except (TypeError, ValueError):
            raise ValueError(f"Paper state {field} is invalid")
        if not math.isfinite(value):
            raise ValueError(f"Paper state {field} must be finite")
    if float(state["cash"]) < 0 or float(state["day_start_equity"]) <= 0:
        raise ValueError("Paper state cash/equity is outside valid bounds")
    if not isinstance(state["daily_locked"], bool):
        raise ValueError("Paper state daily_locked must be boolean")
    if not isinstance(state["trade_count"], int) or state["trade_count"] < 0:
        raise ValueError("Paper state trade_count is invalid")
    attempts = state["day_entry_count"]
    if not isinstance(attempts, int) or not 0 <= attempts <= MAX_DAILY_ENTRIES:
        raise ValueError(
            f"Paper state daily entry count must be between zero and {MAX_DAILY_ENTRIES}"
        )
    first_pnl = state["first_trade_net_pnl"]
    if first_pnl is not None and not math.isfinite(float(first_pnl)):
        raise ValueError("Paper state first-trade PnL must be finite")
    position = state["position"]
    if position is not None:
        required_position = {"qty", "entry_fill", "entry_cost", "stop", "target", "opened_at"}
        if not isinstance(position, dict) or not required_position.issubset(position):
            raise ValueError("Paper position state is incomplete")
        try:
            qty, entry, cost, stop, target = (float(position[k]) for k in
                                               ("qty", "entry_fill", "entry_cost", "stop", "target"))
        except (TypeError, ValueError):
            raise ValueError("Paper position contains invalid numeric values")
        if not all(math.isfinite(x) for x in (qty, entry, cost, stop, target)):
            raise ValueError("Paper position values must be finite")
        if qty <= 0 or entry <= 0 or cost <= 0 or not stop < entry < target:
            raise ValueError("Paper position violates quantity/price invariants")
    if state["schema_version"] == 1:
        # One-time migration of the existing simple paper account into the
        # order/fill ledger. Refuse migration if legacy cost accounting disagrees.
        engine = PaperExecution(fee_rate=FEE_RATE)
        legacy_position = state.get("position")
        if legacy_position is not None:
            order_id = f"migration-entry-{int(legacy_position['opened_at'])}"
            engine.submit_entry(
                order_id, float(legacy_position["qty"]),
                float(legacy_position["stop"]), float(legacy_position["target"]),
                opened_at_ms=int(legacy_position["opened_at"]),
            )
            engine.apply_fill(
                order_id, f"migration-fill-{int(legacy_position['opened_at'])}",
                float(legacy_position["qty"]), float(legacy_position["entry_fill"]),
            )
            expected_cost = (engine.position.entry_notional
                             + engine.position.entry_fees_remaining)
            if not math.isclose(expected_cost, float(legacy_position["entry_cost"]),
                                rel_tol=1e-8, abs_tol=1e-8):
                raise ValueError("Legacy position cost does not reconcile; refusing ledger migration")
        engine.realized_pnl = float(state["realized_pnl"])
        state["execution_engine"] = engine.to_state()
        state["schema_version"] = 2
    else:
        if "execution_engine" not in state:
            raise ValueError("Paper execution ledger missing; refusing to reset account")
        engine = PaperExecution.from_state(state["execution_engine"])
        legacy_position = state.get("position")
        if (legacy_position is None) != (engine.position is None):
            raise ValueError("Legacy position and execution ledger disagree")
        if legacy_position is not None:
            if (not math.isclose(float(legacy_position["qty"]), engine.position.quantity,
                                 rel_tol=1e-8, abs_tol=1e-10)
                    or not math.isclose(float(legacy_position["entry_fill"]),
                                        engine.position.average_entry_price,
                                        rel_tol=1e-8, abs_tol=1e-8)
                    or not math.isclose(float(legacy_position["entry_cost"]),
                                        engine.position.entry_notional + engine.position.entry_fees_remaining,
                                        rel_tol=1e-8, abs_tol=1e-8)):
                raise ValueError("Legacy position and execution ledger values disagree")
        if not math.isclose(float(state["realized_pnl"]), engine.realized_pnl,
                            rel_tol=1e-8, abs_tol=1e-8):
            raise ValueError("Paper realised PnL and execution ledger disagree")
    return state

def save_state(state, path=STATE_PATH):
    path.parent.mkdir(parents=True, exist_ok=True)
    if state.get("schema_version") != 2 or "execution_engine" not in state:
        raise ValueError("Refusing to persist paper state without execution ledger")
    PaperExecution.from_state(state["execution_engine"])
    temp = path.with_suffix(path.suffix + ".tmp")
    with temp.open("w", encoding="utf-8") as handle:
        json.dump(state, handle, indent=2)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temp, path)

def equity(state, mark):
    position = state.get("position")
    return float(state["cash"]) + (position["qty"] * mark if position else 0.0)

def kill_switch_active(path=KILL_PATH):
    return os.getenv("TRADENURO_KILL_SWITCH", "0").strip().lower() in {"1", "true", "yes"} or path.exists()

def _close_position(state, raw_price, reason):
    position = state["position"]
    exit_fill = raw_price * (1.0 - SLIPPAGE_RATE)
    exit_fee = exit_fill * position["qty"] * FEE_RATE
    proceeds = exit_fill * position["qty"] - exit_fee
    engine = PaperExecution.from_state(state["execution_engine"])
    exit_order_id = f"exit-{int(state.get('last_candle_time') or position['opened_at'])}-{state['trade_count']}"
    engine.submit_exit(exit_order_id, position["qty"])
    engine.apply_fill(exit_order_id, f"fill-{exit_order_id}", position["qty"], exit_fill)
    pnl = proceeds - position["entry_cost"]
    if not math.isclose(engine.realized_pnl, float(state["realized_pnl"]) + pnl,
                        rel_tol=1e-8, abs_tol=1e-8):
        raise ValueError("Paper exit PnL does not reconcile with execution ledger")
    state["execution_engine"] = engine.to_state()
    state["cash"] += proceeds
    state["realized_pnl"] += pnl
    state["trade_count"] += 1
    state["wins" if pnl > 0 else "losses"] += 1
    if int(state.get("day_entry_count", 0)) == 1 and state.get("first_trade_net_pnl") is None:
        state["first_trade_net_pnl"] = pnl
    state["position"] = None
    return {"event": "PAPER_EXIT", "reason": reason, "fill": round(exit_fill, 8),
            "net_pnl": round(pnl, 8), "cash": round(state["cash"], 8)}

def process_closed_candle(state, hourly, fifteen, five, mark_price,
                          allow_entries=True, session_open=True):
    """Idempotent closed-5m state transition; simulated fills only."""
    if not five:
        raise ValueError("No closed 5m candles available")
    candle = five[-1]
    candle_time = int(candle[0])
    if state.get("last_candle_time") == candle_time:
        return {"event": "DUPLICATE_CANDLE_IGNORED"}
    if state.get("last_candle_time") is not None and candle_time < int(state["last_candle_time"]):
        raise ValueError("Received stale candle older than persisted state")
    close = float(candle[4])
    day = pakistan_day(candle_time)

    # At Pakistan midnight, close at the previous session's last stored 5m close.
    if state.get("day") is not None and day != state["day"]:
        if state.get("position"):
            _close_position(state, float(state.get("last_candle_close", close)), "pkt_day_end")
        state["day"] = day
        state["day_start_equity"] = equity(state, close)
        state["daily_locked"] = False
        state["day_entry_count"] = 0
        state["first_trade_net_pnl"] = None
    elif state.get("day") is None:
        state["day"] = day
        state["day_start_equity"] = equity(state, close)
        state["day_entry_count"] = 0
        state["first_trade_net_pnl"] = None

    state["last_candle_time"] = candle_time
    state["last_candle_close"] = close
    state["updated_at"] = datetime.now(timezone.utc).isoformat()
    state["last_mark"] = float(mark_price)

    if equity(state, mark_price) <= state["day_start_equity"] * (1.0 - DAILY_LOSS_LIMIT):
        state["daily_locked"] = True

    position = state.get("position")
    if position:
        low, high = float(candle[3]), float(candle[2])
        stop_hit = low <= position["stop"]
        target_hit = high >= position["target"]
        if stop_hit:  # conservative if both are touched in one candle
            return _close_position(state, min(position["stop"], close), "stop_loss")
        if target_hit:
            return _close_position(state, position["target"], "take_profit")
        decision = evaluate_day_setup(hourly, fifteen, five)
        if decision.get("action") == "EXIT":
            return _close_position(state, mark_price, decision.get("reason", "strategy_exit"))

    if (state.get("position") is None and allow_entries and session_open
            and entry_allowed(int(state.get("day_entry_count", 0)),
                              state.get("first_trade_net_pnl"))
            and not state["daily_locked"]):
        decision = evaluate_day_setup(hourly, fifteen, five)
        atr_value = float(decision.get("atr") or 0.0)
        if decision.get("action") == "BUY" and atr_value > 0:
            raw_entry = float(mark_price)
            entry_fill = raw_entry * (1.0 + SLIPPAGE_RATE)
            stop = raw_entry - STOP_ATR_MULTIPLE * atr_value
            risk_budget = equity(state, raw_entry) * RISK_FRACTION
            qty_risk = risk_budget / (raw_entry - stop) if raw_entry > stop else 0.0
            qty_cap = state["cash"] * MAX_NOTIONAL_FRACTION / entry_fill
            qty = min(qty_risk, qty_cap)
            entry_fee = entry_fill * qty * FEE_RATE
            entry_cost = entry_fill * qty + entry_fee
            if qty > 0 and entry_cost <= state["cash"] and stop < entry_fill < target:
                engine = PaperExecution.from_state(state["execution_engine"])
                entry_order_id = f"entry-{candle_time}"
                engine.submit_entry(entry_order_id, qty, stop, target, opened_at_ms=candle_time)
                engine.apply_fill(entry_order_id, f"fill-{entry_order_id}", qty, entry_fill)
                state["execution_engine"] = engine.to_state()
                state["cash"] -= entry_cost
                state["day_entry_count"] = int(state.get("day_entry_count", 0)) + 1
                target = raw_entry + STOP_ATR_MULTIPLE * REWARD_RISK * atr_value
                state["position"] = {
                    "qty": qty, "entry_fill": entry_fill, "entry_cost": entry_cost,
                    "stop": stop, "target": target, "opened_at": candle_time,
                    "setup": decision.get("setup", decision.get("reason", "BUY"))
                }
                state["last_event"] = "PAPER_BUY"
                return {"event": "PAPER_BUY", "fill": round(entry_fill, 8),
                        "qty": round(qty, 8), "stop": round(stop, 8),
                        "target": round(target, 8), "fee": round(entry_fee, 8)}
    state["last_event"] = "KILL_SWITCH_ENTRIES_DISABLED" if not allow_entries else (
        "DAILY_LOSS_LOCK" if state["daily_locked"] else
        ("OUTSIDE_SESSION" if not session_open else "DAILY_TRADE_RULE_LOCK" if not entry_allowed(int(state.get("day_entry_count", 0)), state.get("first_trade_net_pnl")) else "HOLD"))
    return {"event": state["last_event"]}

def write_health(state, status, error=None, path=HEALTH_PATH):
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "service": "TradeNuro live-data paper trader", "mode": "PAPER_ONLY",
        "status": status, "symbol": SYMBOL, "heartbeat_utc": datetime.now(timezone.utc).isoformat(),
        "last_candle_time": state.get("last_candle_time"),
        "equity_usdt": round(equity(state, float(state.get("last_mark", 0) or 0)), 6),
        "trade_count": state.get("trade_count", 0), "daily_locked": state.get("daily_locked", False),
        "live_orders": False, "error": str(error)[:300] if error else None
    }
    temp = path.with_suffix(path.suffix + ".tmp")
    with temp.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temp, path)

def run_once():
    session_open = session_window_open()
    hourly = fetch_closed_candles(interval="1h", limit=250)
    fifteen = fetch_closed_candles(interval="15m", limit=120)
    five = fetch_closed_candles(interval="5m", limit=100)
    if not five:
        raise RuntimeError("Binance returned no closed 5m candles")
    mark = fetch_mark_price()
    state = load_state()
    event = process_closed_candle(state, hourly, fifteen, five, mark,
                                  allow_entries=not kill_switch_active(), session_open=session_open)
    state["last_event"] = event.get("event", "UNKNOWN")
    save_state(state)
    write_health(state, "RUNNING")
    print(json.dumps({"event": event, "cash": round(state["cash"], 6),
                      "equity": round(equity(state, mark), 6),
                      "realized_pnl": round(state["realized_pnl"], 6),
                      "trades": state["trade_count"], "daily_lock": state["daily_locked"],
                      "kill_switch": kill_switch_active(), "session_open": session_open, "live_orders": False}))
    return event

_STOP = False
def _request_stop(_signum, _frame):
    global _STOP
    _STOP = True

def run_forever():
    global _STOP
    signal.signal(signal.SIGTERM, _request_stop)
    signal.signal(signal.SIGINT, _request_stop)
    delay = 2
    while not _STOP:
        try:
            run_once()
            delay = 2
        except Exception as exc:
            try:
                state = load_state()
                write_health(state, "DEGRADED_RETRYING", exc)
            except Exception:
                pass
            print(f"SAFE_RETRY: {type(exc).__name__}: {exc}", flush=True)
            time.sleep(delay)
            delay = min(delay * 2, 60)
            continue
        time.sleep(POLL_SECONDS)
    try:
        state = load_state()
        write_health(state, "STOPPED")
    except Exception:
        pass

if __name__ == "__main__":
    print("TradeNuro continuous live-market PAPER mode; no API keys or live orders.")
    run_forever()
