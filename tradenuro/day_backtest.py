"""Multi-timeframe intraday historical simulator. Paper research only; never places orders."""
import argparse
import json
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from .backtest import FEE_RATE, SLIPPAGE_RATE, fetch_history
from .day_strategy import evaluate_day_setup

DAY_MS = 86_400_000
SESSION_TZ = ZoneInfo("Asia/Karachi")
SESSION_START_HOUR = 21
SESSION_END_HOUR = 22


def _pk_day(timestamp_ms):
    return datetime.fromtimestamp(timestamp_ms / 1000, timezone.utc).astimezone(SESSION_TZ).date().isoformat()


def _in_entry_session(timestamp_ms, start_hour=SESSION_START_HOUR):
    local = datetime.fromtimestamp(timestamp_ms / 1000, timezone.utc).astimezone(SESSION_TZ)
    return int(start_hour) <= local.hour < int(start_hour) + 1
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
                     trade_start_at_ms=None, session_start_hour=SESSION_START_HOUR):
    """Evaluate after each closed 5m candle; execute at the next 5m open.

    A trade is never carried over Pakistan-local midnight. The test window may use older
    candles for indicator warm-up via trade_start_at_ms; those candles are not traded.
    """
    if starting_cash <= 0:
        raise ValueError("Starting cash must be positive.")
    if not isinstance(session_start_hour, int) or not 0 <= session_start_hour <= 23:
        raise ValueError("session_start_hour must be an integer from 0 to 23.")
    _validate_series(hourly, 3_600_000, "1h")
    _validate_series(fifteen_minute, 900_000, "15m")
    _validate_series(five_minute, 300_000, "5m")
    if len(five_minute) < 100:
        raise ValueError("Need at least 100 five-minute candles.")

    cash, position = float(starting_cash), None
    day_key, day_start_equity, locked = None, float(starting_cash), False
    daily_entries, daily_closed_trades, stop_for_day = 0, 0, False
    trades, equity_curve, entries, entry_signal_times = [], [], 0, []
    skipped_warmup = 0
    hourly_ptr = 0
    fifteen_ptr = 0

    def close_position(raw_price):
        nonlocal cash, position, daily_closed_trades, stop_for_day
        cash, pnl = _close_position(cash, position, raw_price, trades)
        position = None
        daily_closed_trades += 1
        if daily_closed_trades >= 2 or (daily_closed_trades == 1 and pnl > 0):
            stop_for_day = True
        return pnl

    for i in range(1, len(five_minute)):
        signal_candle = five_minute[i - 1]
        execution_candle = five_minute[i]
        signal_time = int(signal_candle[0]) + 300_000
        open_time, open_price, high, low, close = execution_candle[:5]
        current_day = _pk_day(int(open_time))

        if current_day != day_key:
            if position is not None:
                # Defensive overnight close; normally the prior day's final bar closes it.
                close_position(open_price)
            day_key = current_day
            day_start_equity = cash
            locked = False
            daily_entries, daily_closed_trades, stop_for_day = 0, 0, False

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
        atr_value = float(signal.get("atr") or 0.0)

        had_position_at_open = position is not None
        if position is not None and action == "EXIT":
            close_position(open_price)
        elif position is not None:
            # Gap-through exits use the worse opening price. If both levels are
            # touched intrabar, stop is selected before target.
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
                close_position(raw_exit)

        if _equity(cash, position, open_price) <= day_start_equity * (1.0 - DAILY_LOSS_LIMIT):
            locked = True

        # Do not close and reopen on the same bar. Signals execute only at next bar open.
        if (position is None and not had_position_at_open and not locked and not stop_for_day
                and daily_entries < 2 and _in_entry_session(signal_time, session_start_hour)
                and action == "BUY" and atr_value > 0):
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
                daily_entries += 1
                entry_signal_times.append(signal_time)
                # Entry bar's remaining range is exposed to the same conservative model.
                stop_hit = open_price <= stop or low <= stop
                target_hit = open_price >= position["target"] or high >= position["target"]
                if stop_hit or target_hit:
                    raw_exit = stop if stop_hit else position["target"]
                    close_position(raw_exit)

        # Day-trading mandate: liquidate before Pakistan-local date changes.
        next_day = None
        if i + 1 < len(five_minute):
            next_day = _pk_day(int(five_minute[i + 1][0]))
        if position is not None and (next_day != current_day or i == len(five_minute) - 1):
            close_position(close)

        marked = _equity(cash, position, close)
        if marked <= day_start_equity * (1.0 - DAILY_LOSS_LIMIT):
            locked = True
        equity_curve.append(marked)

    final_equity = cash + (position["qty"] * five_minute[-1][4] if position else 0.0)
    if position:
        close_position(five_minute[-1][4])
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
        "execution": "signal on closed 5m candle; next 5m open; stop-first; Pakistan-local end-of-day liquidation",
        "risk": "0.5% equity risk budget; 25% notional cap; 2% daily loss lock",
        "entry_session": f"{session_start_hour:02d}:00-{(session_start_hour + 1) % 24:02d}:00 Asia/Karachi (PKT), based on completed 5m signal candle close",
        "all_entries_inside_session": all(_in_entry_session(ts, session_start_hour) for ts in entry_signal_times),
        "daily_trade_rule": "first net win stops the day; first loss/breakeven permits one final trade; second close stops",
        "daily_reset_timezone": "Asia/Karachi",
        "warmup_candles_skipped": skipped_warmup,
        "live_orders": False,
    }


def walk_forward_day_report(hourly, fifteen_minute, five_minute, starting_cash=100.0,
                            train_fraction=0.70, session_start_hour=SESSION_START_HOUR):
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
    train = run_day_backtest(train_h, train_m15, train5, starting_cash,
                             session_start_hour=session_start_hour)
    test = run_day_backtest(hourly, fifteen_minute, test5, starting_cash,
                            trade_start_at_ms=cutoff, session_start_hour=session_start_hour)
    return {
        "available": True, "train_fraction": train_fraction,
        "session_start_hour_pkt": session_start_hour,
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


def compare_hourly_sessions(hourly, fifteen_minute, five_minute, starting_cash=100.0):
    """Run identical full-period and chronological holdout tests for all 24 PKT hours."""
    results = []
    for hour in range(24):
        full = run_day_backtest(hourly, fifteen_minute, five_minute, starting_cash,
                                session_start_hour=hour)
        wf = walk_forward_day_report(hourly, fifteen_minute, five_minute, starting_cash,
                                     session_start_hour=hour)
        results.append({
            "session_pkt": f"{hour:02d}:00-{(hour + 1) % 24:02d}:00",
            "full_period_return_pct": full["net_return_pct"],
            "full_period_trades": full["closed_trades"],
            "full_period_max_drawdown_pct": full["max_drawdown_pct"],
            "full_period_profit_factor": full["profit_factor"],
            "holdout_available": wf.get("available", False),
            "holdout_return_pct": wf.get("holdout_net_return_pct"),
            "holdout_trades": wf.get("holdout_trades"),
            "holdout_max_drawdown_pct": wf.get("holdout_max_drawdown_pct"),
            "all_entries_inside_session": full["all_entries_inside_session"],
        })
    # No single metric chooses the winner: prioritize positive holdout, then sample size,
    # then drawdown. Sessions with fewer than 10 holdout trades are marked insufficient.
    for item in results:
        item["evidence_sufficient"] = bool(
            item["holdout_available"] and (item["holdout_trades"] or 0) >= 10
        )
    results.sort(key=lambda x: (
        x["evidence_sufficient"],
        x["holdout_return_pct"] if x["holdout_return_pct"] is not None else -1e9,
        x["holdout_trades"] or 0,
        -(x["holdout_max_drawdown_pct"] or 1e9),
    ), reverse=True)
    return {
        "symbol": "BTCUSDT",
        "lookback_days": (int(five_minute[-1][0]) - int(five_minute[0][0])) // DAY_MS,
        "timezone": "Asia/Karachi",
        "strategy_unchanged": True,
        "paper_only": True,
        "ranking_note": "Evidence sufficiency requires at least 10 chronological holdout trades; ranking is exploratory, not proof of future profitability.",
        "sessions": results,
        "best_evidence_candidate": next((x for x in results if x["evidence_sufficient"]), None),
    }


def main():
    parser = argparse.ArgumentParser(description="TradeNuro multi-timeframe day-trading paper research")
    parser.add_argument("--symbol", default="BTCUSDT")
    parser.add_argument("--days", type=int, default=90)
    parser.add_argument("--cash", type=float, default=100.0)
    parser.add_argument("--output", default="tradenuro_day_backtest.json")
    parser.add_argument("--compare-hours", action="store_true",
                        help="Compare all 24 one-hour Asia/Karachi entry windows.")
    args = parser.parse_args()
    if args.days < 10:
        raise ValueError("Use at least 10 days for this intraday research run.")
    hourly = fetch_history(args.symbol, "1h", args.days + 5)
    fifteen = fetch_history(args.symbol, "15m", args.days + 2)
    five = fetch_history(args.symbol, "5m", args.days)
    if args.compare_hours:
        report = compare_hourly_sessions(hourly, fifteen, five, args.cash)
    else:
        report = run_day_backtest(hourly, fifteen, five, args.cash)
        report["walk_forward"] = walk_forward_day_report(hourly, fifteen, five, args.cash)
    report.update({"symbol": args.symbol, "lookback_days": args.days,
                   "strategy": "1h trend + 15m breakout/pullback + 5m confirmation"})
    with open(args.output, "w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
