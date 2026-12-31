"""Multi-timeframe intraday historical simulator. Paper research only; never places orders."""
import argparse
import json
from collections import Counter
from datetime import datetime, timezone

from .session_rules import PKT, pakistan_day, session_window_open, entry_allowed

from .backtest import FEE_RATE, SLIPPAGE_RATE, fetch_history
from .day_strategy import evaluate_day_setup

DAY_MS = 86_400_000
RISK_FRACTION = 0.005
DAILY_LOSS_LIMIT = 0.02
MAX_NOTIONAL_FRACTION = 0.25
STOP_ATR_MULTIPLE = 2.0
REWARD_RISK = 2.0


def _equity(cash, position, mark):
    return cash + (position["qty"] * mark if position else 0.0)


def _fill(price, side):
    return price * (1.0 + SLIPPAGE_RATE if side == "buy" else 1.0 - SLIPPAGE_RATE)


def _close_position(cash, position, raw_price, trades):
    exit_fill = _fill(raw_price, "sell")
    exit_fee = exit_fill * position["qty"] * FEE_RATE
    pnl = ((exit_fill - position["entry_fill"]) * position["qty"]
           - position["entry_fee"] - exit_fee)
    cash += exit_fill * position["qty"] - exit_fee
    trades.append(pnl)
    return cash, pnl


def _validate_series(candles, interval_ms, label):
    if len(candles) < 2:
        raise ValueError(f"Not enough {label} candles.")
    previous = None
    for row in candles:
        if len(row) < 6:
            raise ValueError(f"Malformed {label} candle.")
        ts = int(row[0])
        values = [float(x) for x in row[1:6]]
        o, h, low, close, volume = values
        if min(o, h, low, close) <= 0 or volume < 0 or h < max(o, low, close) or low > min(o, h, close):
            raise ValueError(f"Invalid OHLCV values in {label}.")
        if previous is not None and ts - previous != interval_ms:
            raise ValueError(f"{label} candles must be strictly ordered and gap-free.")
        previous = ts


def run_day_backtest(hourly, fifteen_minute, five_minute, starting_cash=100.0,
                     trade_start_at_ms=None, session_start_pk=None):
    """Evaluate after each closed 5m candle; execute at the next 5m open.

    A trade is never carried over Pakistan Standard Time midnight. The test window may use older
    candles for indicator warm-up via trade_start_at_ms; those candles are not traded.
    """
    if starting_cash <= 0:
        raise ValueError("Starting cash must be positive.")
    _validate_series(hourly, 3_600_000, "1h")
    _validate_series(fifteen_minute, 900_000, "15m")
    _validate_series(five_minute, 300_000, "5m")
    if len(five_minute) < 100:
        raise ValueError("Need at least 100 five-minute candles.")

    cash, position = float(starting_cash), None
    day_key, day_start_equity, locked = None, float(starting_cash), False
    day_entry_count, first_trade_net_pnl = 0, None
    daily_entries = {}
    daily_first_trade_net_pnl = {}

    def capture_first_trade_pnl(pnl):
        nonlocal first_trade_net_pnl
        if day_entry_count == 1 and first_trade_net_pnl is None:
            first_trade_net_pnl = pnl
            daily_first_trade_net_pnl[day_key] = pnl

    session_start_pk = session_start_pk or __import__("os").getenv("TRADENURO_SESSION_START_PK", "21:00")
    trades, equity_curve, entries = [], [], 0
    skipped_warmup = 0
    signal_actions = Counter()
    signal_reasons = Counter()
    buy_gate_blocks = Counter()
    buy_signal_hours_pk = Counter()
    buy_signal_minutes_pk = []
    hourly_ptr = 0
    fifteen_ptr = 0

    for i in range(1, len(five_minute)):
        signal_candle = five_minute[i - 1]
        execution_candle = five_minute[i]
        signal_time = int(signal_candle[0]) + 300_000
        open_time, open_price, high, low, close = execution_candle[:5]
        current_day = pakistan_day(int(open_time))

        if current_day != day_key:
            if position is not None:
                # Defensive close at the prior PKT day's last observed close.
                cash, pnl = _close_position(cash, position, float(five_minute[i - 1][4]), trades)
                capture_first_trade_pnl(pnl)
                position = None
            day_key = current_day
            day_start_equity = cash
            locked = False
            day_entry_count, first_trade_net_pnl = 0, None

        if trade_start_at_ms is not None and int(open_time) < trade_start_at_ms:
            skipped_warmup += 1
            equity_curve.append(cash)
            continue

        # Advance higher-timeframe cursors once. Pass only a bounded indicator
        # warm-up window so the 90-day 5m simulation remains computationally viable.
        while (hourly_ptr < len(hourly)
               and int(hourly[hourly_ptr][0]) + 3_600_000 <= signal_time):
            hourly_ptr += 1
        while (fifteen_ptr < len(fifteen_minute)
               and int(fifteen_minute[fifteen_ptr][0]) + 900_000 <= signal_time):
            fifteen_ptr += 1
        history1h = hourly[max(0, hourly_ptr - 200):hourly_ptr]
        history15 = fifteen_minute[max(0, fifteen_ptr - 100):fifteen_ptr]
        history5 = five_minute[max(0, i - 30):i]
        signal = evaluate_day_setup(history1h, history15, history5)
        action = signal.get("action", "HOLD")
        signal_actions[action] += 1
        signal_reasons[str(signal.get("reason", "unspecified"))] += 1
        signal_dt_pk = datetime.fromtimestamp(signal_time / 1000, timezone.utc).astimezone(PKT)
        session_open = session_window_open(
            datetime.fromtimestamp(signal_time / 1000, timezone.utc), session_start_pk
        )
        if action == "BUY":
            buy_signal_hours_pk[f"{signal_dt_pk.hour:02d}"] += 1
            buy_signal_minutes_pk.append(signal_dt_pk.hour * 60 + signal_dt_pk.minute)
        atr_value = float(signal.get("atr") or 0.0)

        had_position_at_open = position is not None
        if position is not None:
            # Protective stop/target checks take priority over strategy exits.
            stop_hit = open_price <= position["stop"] or low <= position["stop"]
            target_hit = open_price >= position["target"] or high >= position["target"]
            if stop_hit or target_hit:
                if open_price <= position["stop"]:
                    raw_exit = open_price
                elif open_price >= position["target"]:
                    raw_exit = open_price
                elif stop_hit:
                    raw_exit = position["stop"]
                else:
                    raw_exit = position["target"]
                cash, pnl = _close_position(cash, position, raw_exit, trades)
                capture_first_trade_pnl(pnl)
                position = None
            elif action == "EXIT":
                cash, pnl = _close_position(cash, position, open_price, trades)
                capture_first_trade_pnl(pnl)
                position = None

        if _equity(cash, position, open_price) <= day_start_equity * (1.0 - DAILY_LOSS_LIMIT):
            locked = True

        # Do not close and reopen on the same bar. Signals execute only at next bar open.
        can_enter_today = entry_allowed(day_entry_count, first_trade_net_pnl)
        if action == "BUY":
            if position is not None or had_position_at_open:
                buy_gate_blocks["position_already_open_or_just_closed"] += 1
            elif locked:
                buy_gate_blocks["daily_loss_lock"] += 1
            elif not session_open:
                buy_gate_blocks["outside_session"] += 1
            elif not can_enter_today:
                buy_gate_blocks["daily_entry_cap"] += 1
            elif atr_value <= 0:
                buy_gate_blocks["missing_or_invalid_atr"] += 1

        if (position is None and not had_position_at_open and not locked
                and session_open and can_enter_today and action == "BUY" and atr_value > 0):
            stop = open_price - STOP_ATR_MULTIPLE * atr_value
            risk_budget = _equity(cash, None, open_price) * RISK_FRACTION
            qty_by_risk = risk_budget / (open_price - stop) if open_price > stop else 0.0
            entry_fill = _fill(open_price, "buy")
            qty_by_cap = cash * MAX_NOTIONAL_FRACTION / entry_fill
            qty = min(qty_by_risk, qty_by_cap)
            entry_fee = entry_fill * qty * FEE_RATE
            if qty > 0 and entry_fill * qty + entry_fee <= cash:
                position = {
                    "qty": qty, "entry_fill": entry_fill, "entry_fee": entry_fee,
                    "stop": stop, "target": open_price + STOP_ATR_MULTIPLE * REWARD_RISK * atr_value,
                }
                cash -= entry_fill * qty + entry_fee
                entries += 1
                day_entry_count += 1
                daily_entries[current_day] = day_entry_count
                # Entry bar's remaining range is exposed to the same conservative model.
                stop_hit = open_price <= stop or low <= stop
                target_hit = open_price >= position["target"] or high >= position["target"]
                if stop_hit or target_hit:
                    raw_exit = stop if stop_hit else position["target"]
                    cash, pnl = _close_position(cash, position, raw_exit, trades)
                    capture_first_trade_pnl(pnl)
                    position = None

        # Day-trading mandate: liquidate before Pakistan Standard Time date changes.
        next_day = None
        if i + 1 < len(five_minute):
            next_day = pakistan_day(int(five_minute[i + 1][0]))
        if position is not None and (next_day != current_day or i == len(five_minute) - 1):
            cash, pnl = _close_position(cash, position, close, trades)
            capture_first_trade_pnl(pnl)
            position = None

        marked = _equity(cash, position, close)
        if marked <= day_start_equity * (1.0 - DAILY_LOSS_LIMIT):
            locked = True
        equity_curve.append(marked)

    final_equity = cash + (position["qty"] * five_minute[-1][4] if position else 0.0)
    if position:
        cash, _ = _close_position(cash, position, five_minute[-1][4], trades)
        position = None
        final_equity = cash

    peak, max_drawdown = float(starting_cash), 0.0
    for value in equity_curve + [final_equity]:
        peak = max(peak, value)
        if peak:
            max_drawdown = max(max_drawdown, (peak - value) / peak)
    wins = [x for x in trades if x > 0]
    losses = [x for x in trades if x < 0]
    gross_win, gross_loss = sum(wins), abs(sum(losses))
    # Buy-and-hold uses the first tradable 5m open and identical fee/slippage.
    first_index = next((i for i, c in enumerate(five_minute)
                        if trade_start_at_ms is None or int(c[0]) >= trade_start_at_ms), 0)
    buy_entry = _fill(float(five_minute[first_index][1]), "buy")
    buy_qty = starting_cash / (buy_entry * (1.0 + FEE_RATE))
    buy_exit = _fill(float(five_minute[-1][4]), "sell")
    buy_hold_final = buy_qty * buy_exit * (1.0 - FEE_RATE)

    one_hour_window_signal_counts = {
        f"{hour:02d}:00": sum(
            1 for minute in buy_signal_minutes_pk
            if 0 <= (minute - hour * 60) % 1440 < 60
        )
        for hour in range(24)
    }

    return {
        "candles_5m": len(five_minute), "candles_15m": len(fifteen_minute),
        "candles_1h": len(hourly), "entries": entries, "closed_trades": len(trades),
        "starting_cash_usdt": round(starting_cash, 4),
        "final_equity_usdt": round(final_equity, 4),
        "net_return_pct": round((final_equity / starting_cash - 1) * 100, 3),
        "buy_hold_final_usdt": round(buy_hold_final, 4),
        "buy_hold_return_pct": round((buy_hold_final / starting_cash - 1) * 100, 3),
        "max_drawdown_pct": round(max_drawdown * 100, 3),
        "win_rate_pct": round(len(wins) / len(trades) * 100, 2) if trades else 0.0,
        "profit_factor": round(gross_win / gross_loss, 3) if gross_loss else ("inf" if gross_win else 0.0),
        "average_trade_usdt": round(sum(trades) / len(trades), 4) if trades else 0.0,
        "fees_and_slippage": "0.10% fee + 0.05% adverse slippage per side",
        "execution": "signal on closed 5m candle; next 5m open; stop-first; PKT end-of-day liquidation",
        "risk": "0.5% equity risk budget; 25% notional cap; 2% daily loss lock",
        "warmup_candles_skipped": skipped_warmup,
        "diagnostics": {
            "evaluated_signals": int(sum(signal_actions.values())),
            "signal_actions": dict(sorted(signal_actions.items())),
            "signal_reasons": dict(signal_reasons.most_common()),
            "buy_gate_blocks": dict(buy_gate_blocks),
            "buy_signal_hours_pk": dict(sorted(buy_signal_hours_pk.items())),
            "one_hour_window_signal_counts": one_hour_window_signal_counts,
            "entries_executed": entries,
        },
        "session_window_pk": session_start_pk,
        "daily_attempt_rule": "up to 30 entries per PKT day; valid signals only; one-hour session and risk locks still apply",
        "day_timezone": "Asia/Karachi (PKT)",
        "max_entries_per_pkt_day": max(daily_entries.values(), default=0),
        "daily_entry_counts": daily_entries,
        "daily_first_trade_net_pnl_usdt": daily_first_trade_net_pnl,
        "live_orders": False,
    }


def walk_forward_day_report(hourly, fifteen_minute, five_minute, starting_cash=100.0,
                            train_fraction=0.70):
    if not 0.5 <= train_fraction <= 0.85:
        raise ValueError("train_fraction must be between 0.50 and 0.85.")
    split = int(len(five_minute) * train_fraction)
    # 55 hourly candles plus alignment margin for EMA50 and ATR warm-up.
    warmup_ms = 60 * 3_600_000
    cutoff = int(five_minute[split][0])
    warmup_start = cutoff - warmup_ms
    train5 = five_minute[:split]
    test5 = [c for c in five_minute if int(c[0]) >= warmup_start]
    if len(train5) < 100 or len(test5) < 100:
        return {"available": False, "reason": "not_enough_candles_for_holdout"}
    train_end = int(train5[-1][0]) + 300_000
    train_h = [c for c in hourly if int(c[0]) + 3_600_000 <= train_end]
    train_m15 = [c for c in fifteen_minute if int(c[0]) + 900_000 <= train_end]
    train = run_day_backtest(train_h, train_m15, train5, starting_cash)
    test = run_day_backtest(hourly, fifteen_minute, test5, starting_cash,
                            trade_start_at_ms=cutoff)
    return {
        "available": True, "train_fraction": train_fraction,
        "train_net_return_pct": train["net_return_pct"],
        "train_buy_hold_return_pct": train["buy_hold_return_pct"],
        "train_max_drawdown_pct": train["max_drawdown_pct"],
        "train_trades": train["closed_trades"],
        "holdout_net_return_pct": test["net_return_pct"],
        "holdout_buy_hold_return_pct": test["buy_hold_return_pct"],
        "holdout_max_drawdown_pct": test["max_drawdown_pct"],
        "holdout_trades": test["closed_trades"],
        "holdout_profit_factor": test["profit_factor"],
        "holdout_warmup_5m_candles": test["warmup_candles_skipped"],
        "interpretation": "Chronological final 30% held out; prior 60 hours supply indicators only and are not traded.",
    }



def session_comparison_report(hourly, fifteen_minute, five_minute, starting_cash=100.0,
                              train_fraction=0.70, minimum_train_trades=10):
    """Compare all 24 PKT one-hour sessions on training data, then test one preselected session.

    Session selection uses training data only. The final chronological holdout is run once
    for the selected candidate, avoiding selection of the best of 24 holdout outcomes.
    This is research evidence, not a production approval or proof of a durable edge.
    """
    if not 0.5 <= train_fraction <= 0.85:
        raise ValueError("train_fraction must be between 0.50 and 0.85.")
    if not isinstance(minimum_train_trades, int) or minimum_train_trades < 1:
        raise ValueError("minimum_train_trades must be a positive integer.")
    split = int(len(five_minute) * train_fraction)
    cutoff = int(five_minute[split][0])
    warmup_start = cutoff - 60 * 3_600_000
    train5 = five_minute[:split]
    test5 = [c for c in five_minute if int(c[0]) >= warmup_start]
    if len(train5) < 100 or len(test5) < 100:
        return {"available": False, "reason": "not_enough_candles_for_holdout",
                "sessions": [], "selected_session_start_pk": None}

    train_end = int(train5[-1][0]) + 300_000
    train_h = [c for c in hourly if int(c[0]) + 3_600_000 <= train_end]
    train_m15 = [c for c in fifteen_minute if int(c[0]) + 900_000 <= train_end]
    sessions = []
    for hour in range(24):
        session = f"{hour:02d}:00"
        result = run_day_backtest(train_h, train_m15, train5, starting_cash,
                                  session_start_pk=session)
        pf = result["profit_factor"]
        eligible = (
            result["closed_trades"] >= minimum_train_trades
            and isinstance(pf, (int, float)) and pf > 1.0
            and result["net_return_pct"] > 0
        )
        sessions.append({
            "session_start_pk": session,
            "train_entries": result["entries"],
            "train_closed_trades": result["closed_trades"],
            "train_net_return_pct": result["net_return_pct"],
            "train_max_drawdown_pct": result["max_drawdown_pct"],
            "train_win_rate_pct": result["win_rate_pct"],
            "train_profit_factor": pf,
            "eligible_for_holdout": eligible,
        })

    eligible_sessions = [row for row in sessions if row["eligible_for_holdout"]]
    selected = max(eligible_sessions, key=lambda row: row["train_net_return_pct"]) if eligible_sessions else None
    holdout = None
    if selected is not None:
        test = run_day_backtest(hourly, fifteen_minute, test5, starting_cash,
                                trade_start_at_ms=cutoff,
                                session_start_pk=selected["session_start_pk"])
        holdout = {
            "net_return_pct": test["net_return_pct"],
            "buy_hold_return_pct": test["buy_hold_return_pct"],
            "max_drawdown_pct": test["max_drawdown_pct"],
            "closed_trades": test["closed_trades"],
            "win_rate_pct": test["win_rate_pct"],
            "profit_factor": test["profit_factor"],
            "warmup_5m_candles": test["warmup_candles_skipped"],
        }
    return {
        "available": True,
        "train_fraction": train_fraction,
        "minimum_train_trades": minimum_train_trades,
        "selection_rule": (
            "Training only: positive net return, profit factor > 1.0, and at least "
            f"{minimum_train_trades} closed trades; highest training net return wins."
        ),
        "selected_session_start_pk": selected["session_start_pk"] if selected else None,
        "selected_session_holdout": holdout,
        "sessions": sessions,
        "interpretation": (
            "All 24 sessions are compared on the first chronological training segment. "
            "At most one session selected using training data is evaluated on the final "
            "holdout. A single holdout result is not proof of robustness; repeat on a later "
            "untouched period and require sustained paper execution before any live review."
        ),
    }


def main():
    parser = argparse.ArgumentParser(description="TradeNuro multi-timeframe day-trading paper research")
    parser.add_argument("--symbol", default="BTCUSDT")
    parser.add_argument("--days", type=int, default=90)
    parser.add_argument("--cash", type=float, default=100.0)
    parser.add_argument("--output", default="tradenuro_day_backtest.json")
    args = parser.parse_args()
    if args.days < 10:
        raise ValueError("Use at least 10 days for this intraday research run.")
    hourly = fetch_history(args.symbol, "1h", args.days + 5)
    fifteen = fetch_history(args.symbol, "15m", args.days + 2)
    five = fetch_history(args.symbol, "5m", args.days)
    report = run_day_backtest(hourly, fifteen, five, args.cash,
                               session_start_pk=__import__("os").getenv("TRADENURO_SESSION_START_PK", "21:00"))
    report["walk_forward"] = walk_forward_day_report(hourly, fifteen, five, args.cash)
    report["session_comparison"] = session_comparison_report(hourly, fifteen, five, args.cash)
    report.update({"symbol": args.symbol, "lookback_days": args.days,
                   "strategy": "1h trend + 15m breakout/pullback + 5m confirmation"})
    with open(args.output, "w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
