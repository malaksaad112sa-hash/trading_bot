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
from .session_rules import entry_allowed, session_window_open, pakistan_day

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

def trading_day(timestamp_ms):
    return pakistan_day(timestamp_ms)

def utc_day(timestamp_ms):
    """Backward-compatible name; daily accounting uses Pakistan-local dates."""
    return pakistan_day(timestamp_ms)

def entry_session_open(candle_close_ms):
    """Entry permission is based on the completed candle's PKT close time."""
    return session_window_open(datetime.fromtimestamp(candle_close_ms / 1000, timezone.utc))

def _request_json(path):
    request = Request(BASE_URL + path, headers={"User-Agent": "TradeNuroAI-paper/1.0"})
    with urlopen(request, timeout=15) as response:
        return json.loads(response.read().decode("utf-8"))

def _finite_float(value, label, positive=False):
    if isinstance(value, bool):
        raise ValueError(f"{label} must be numeric")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label} must be numeric") from exc
    if not math.isfinite(number) or (positive and number <= 0):
        qualifier = "finite and positive" if positive else "finite"
        raise ValueError(f"{label} must be {qualifier}")
    return number

def _validate_candle_for_exit(candle):
    if not isinstance(candle, (list, tuple)) or len(candle) < 6:
        raise ValueError("Malformed 5m candle")
    open_price, high, low, close, _ = (
        _finite_float(value, "5m OHLCV value") for value in candle[1:6]
    )
    if close <= 0 or min(open_price, high, low) <= 0 or high < low:
        raise ValueError("Invalid 5m OHLCV values")
    return open_price, high, low, close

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
    return _finite_float(price, "Exchange mark price", positive=True)

def default_state():
    return {
        "schema_version": 1, "symbol": SYMBOL, "cash": STARTING_CASH,
        "position": None, "day": None, "day_start_equity": STARTING_CASH,
        "daily_locked": False, "realized_pnl": 0.0, "trade_count": 0,
        "day_entry_count": 0, "first_trade_net_pnl": None,
        "daily_entry_count": 0, "daily_wins": 0, "daily_losses": 0,
        "daily_trade_stop": False,
        "wins": 0, "losses": 0, "last_candle_time": None, "last_event": "STARTED",
        "updated_at": None
    }

def load_state(path=STATE_PATH):
    if not path.exists():
        return default_state()
    with path.open("r", encoding="utf-8") as handle:
        state = json.load(handle)
    required = {"schema_version", "symbol", "cash", "position", "day",
                "day_start_equity", "daily_locked", "realized_pnl", "trade_count",
                "last_candle_time"}
    if not isinstance(state, dict) or not required.issubset(state) or state["schema_version"] != 1:
        raise ValueError("Paper state file is invalid; refusing to reset account state")
    if state["symbol"] != SYMBOL:
        raise ValueError("Paper state symbol mismatch; refusing to use another account")
    numeric_fields = ("cash", "day_start_equity", "realized_pnl")
    for field in numeric_fields:
        state[field] = _finite_float(state[field], f"Paper state {field}")
    if state["cash"] < 0 or state["day_start_equity"] <= 0:
        raise ValueError("Paper state cash/equity is outside valid bounds")
    for optional_field in ("last_candle_close", "last_mark"):
        if state.get(optional_field) is not None:
            state[optional_field] = _finite_float(
                state[optional_field], f"Paper state {optional_field}", positive=True
            )
    state.setdefault("day_entry_count", 0)
    state.setdefault("first_trade_net_pnl", None)
    state.setdefault("daily_entry_count", state.get("day_entry_count", 0))
    state.setdefault("day_entry_count", state.get("daily_entry_count", 0))
    if int(state["daily_entry_count"]) != int(state["day_entry_count"]):
        raise ValueError("Paper state daily entry counters disagree")
    state.setdefault("daily_wins", 0)
    state.setdefault("daily_losses", 0)
    state.setdefault("daily_trade_stop", False)
    if not isinstance(state["daily_locked"], bool):
        raise ValueError("Paper state daily_locked must be boolean")
    if not isinstance(state["daily_trade_stop"], bool):
        raise ValueError("Paper state daily_trade_stop must be boolean")
    if not isinstance(state["trade_count"], int) or state["trade_count"] < 0:
        raise ValueError("Paper state trade_count is invalid")
    attempts = state["daily_entry_count"]
    if not isinstance(attempts, int) or not 0 <= attempts <= 2:
        raise ValueError("Paper state daily entry count must be between zero and two")
    first_pnl = state["first_trade_net_pnl"]
    if first_pnl is not None:
        state["first_trade_net_pnl"] = _finite_float(first_pnl, "Paper state first-trade PnL")
        first_pnl = state["first_trade_net_pnl"]
    if attempts == 2 and (first_pnl is None or first_pnl >= 0):
        raise ValueError("Second daily entry requires a first-trade net loss")
    position = state["position"]
    if position is not None:
        required_position = {"qty", "entry_fill", "entry_cost", "stop", "target", "opened_at"}
        if not isinstance(position, dict) or not required_position.issubset(position):
            raise ValueError("Paper position state is incomplete")
        for key in ("qty", "entry_fill", "entry_cost", "stop", "target"):
            position[key] = _finite_float(position[key], f"Paper position {key}")
        qty, entry, cost, stop, target = (position[k] for k in
                                           ("qty", "entry_fill", "entry_cost", "stop", "target"))
        if qty <= 0 or entry <= 0 or cost <= 0 or not stop < entry < target:
            raise ValueError("Paper position violates quantity/price invariants")
    return state

def save_state(state, path=STATE_PATH):
    path.parent.mkdir(parents=True, exist_ok=True)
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
    pnl = proceeds - position["entry_cost"]
    state["cash"] += proceeds
    state["realized_pnl"] += pnl
    state["trade_count"] += 1
    state["wins" if pnl > 0 else "losses"] += 1
    attempts = int(state.get("daily_entry_count", state.get("day_entry_count", 0)))
    state["daily_entry_count"] = attempts
    state["day_entry_count"] = attempts
    if pnl > 0:
        state["daily_wins"] = int(state.get("daily_wins", 0)) + 1
    elif pnl < 0:
        state["daily_losses"] = int(state.get("daily_losses", 0)) + 1
    if attempts == 1 and state.get("first_trade_net_pnl") is None:
        state["first_trade_net_pnl"] = pnl
    # A win or breakeven ends the day; a second completed trade always ends it.
    if pnl >= 0 or attempts >= 2:
        state["daily_trade_stop"] = True
    state["position"] = None
    return {"event": "PAPER_EXIT", "reason": reason, "fill": round(exit_fill, 8),
            "net_pnl": round(pnl, 8), "cash": round(state["cash"], 8)}

def process_closed_candle(state, hourly, fifteen, five, mark_price,
                          allow_entries=True, session_open=True):
    """Idempotent closed-5m state transition; simulated fills only."""
    if not five:
        raise ValueError("No closed 5m candles available")
    mark_price = _finite_float(mark_price, "Mark price", positive=True)
    candle = five[-1]
    candle_open, high, low, close = _validate_candle_for_exit(candle)
    candle_time = int(candle[0])
    if state.get("last_candle_time") == candle_time:
        return {"event": "DUPLICATE_CANDLE_IGNORED"}
    if state.get("last_candle_time") is not None and candle_time < int(state["last_candle_time"]):
        raise ValueError("Received stale candle older than persisted state")
    candle_close_time = candle_time + 300_000
    day = pakistan_day(candle_close_time)
    state["day_entry_count"] = int(state.get("daily_entry_count", state.get("day_entry_count", 0)))
    state["daily_entry_count"] = state["day_entry_count"]
    day_end_event = None

    # Liquidate at the last completed candle belonging to the prior PKT day, even
    # if a delayed scan's latest candle has already crossed into the new day.
    if state.get("day") is not None and day != state["day"]:
        if state.get("position"):
            prior_day_candles = [
                row for row in five
                if pakistan_day(int(row[0])) == state["day"]
            ]
            exit_price = float(prior_day_candles[-1][4]) if prior_day_candles else close
            day_end_event = _close_position(state, exit_price, "pkt_day_end")
        state["day"] = day
        state["day_start_equity"] = equity(state, close)
        state["daily_locked"] = False
        state["day_entry_count"] = 0
        state["daily_entry_count"] = 0
        state["daily_wins"] = 0
        state["daily_losses"] = 0
        state["daily_trade_stop"] = False
        state["first_trade_net_pnl"] = None
    elif state.get("day") is None:
        state["day"] = day
        state["day_start_equity"] = equity(state, close)

    state["last_candle_time"] = candle_time
    state["last_candle_close"] = close
    state["updated_at"] = datetime.now(timezone.utc).isoformat()
    state["last_mark"] = float(mark_price)

    if equity(state, mark_price) <= state["day_start_equity"] * (1.0 - DAILY_LOSS_LIMIT):
        state["daily_locked"] = True

    position = state.get("position")
    if position:
        stop_hit = low <= position["stop"]
        target_hit = high >= position["target"]
        # Match the backtester: respect opening gaps beyond a level, otherwise
        # fill at the protective level. Stop wins if both are touched intrabar.
        if candle_open <= position["stop"]:
            return _close_position(state, candle_open, "stop_loss")
        if candle_open >= position["target"]:
            return _close_position(state, candle_open, "take_profit")
        if stop_hit:
            return _close_position(state, position["stop"], "stop_loss")
        if target_hit:
            return _close_position(state, position["target"], "take_profit")
        decision = evaluate_day_setup(hourly, fifteen, five)
        if decision.get("action") == "EXIT":
            return _close_position(state, mark_price, decision.get("reason", "strategy_exit"))

    candle_session_open = session_window_open(
        datetime.fromtimestamp(candle_close_time / 1000, timezone.utc)
    )
    session_open = bool(session_open) and candle_session_open
    if (state.get("position") is None and allow_entries and session_open
            and entry_allowed(int(state.get("daily_entry_count", 0)),
                              state.get("first_trade_net_pnl"))
            and not state.get("daily_trade_stop", False)
            and int(state.get("daily_entry_count", 0)) < 2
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
            if qty > 0 and entry_cost <= state["cash"]:
                state["cash"] -= entry_cost
                state["day_entry_count"] = int(state.get("daily_entry_count", 0)) + 1
                state["daily_entry_count"] = state["day_entry_count"]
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
    if day_end_event is not None:
        state["last_event"] = day_end_event["event"]
        return day_end_event
    state["last_event"] = "KILL_SWITCH_ENTRIES_DISABLED" if not allow_entries else (
        "DAILY_LOSS_LOCK" if state["daily_locked"] else
        ("DAILY_TRADE_LIMIT_REACHED" if state.get("daily_trade_stop", False) or
         int(state.get("daily_entry_count", 0)) >= 2 else
         "OUTSIDE_SESSION" if not session_open else "HOLD"))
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

def validate_fresh_5m_candles(five, now_ms, max_age_ms=15 * 60_000):
    """Fail closed when the latest completed 5m market candle is stale."""
    if not five:
        raise RuntimeError("No closed 5m candles available")
    latest_close_ms = int(five[-1][0]) + 300_000
    age_ms = int(now_ms) - latest_close_ms
    if age_ms < 0:
        raise RuntimeError("Latest 5m candle close is in the future")
    if age_ms > max_age_ms:
        raise RuntimeError(f"Stale 5m market data: latest close is {age_ms // 60_000} minutes old")
    return age_ms

def run_once():
    session_open = session_window_open()
    hourly = fetch_closed_candles(interval="1h", limit=250)
    fifteen = fetch_closed_candles(interval="15m", limit=120)
    five = fetch_closed_candles(interval="5m", limit=100)
    validate_fresh_5m_candles(five, int(time.time() * 1000))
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
