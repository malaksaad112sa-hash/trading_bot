"""Efficient, closed-candle historical backtester for TradeNuro's adaptive strategy.

Signals are formed only from completed candles and executed at the next candle open.
Fees and adverse slippage are charged on both sides. Stop is assumed before target
when both are touched in one candle. This module never sends exchange orders.
"""
import argparse
import csv
import io
import json
import time
import zipfile
from calendar import monthrange\nfrom datetime import datetime, timedelta, timezone
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .config import SETTINGS

FEE_RATE = 0.001
SLIPPAGE_RATE = 0.0005
INTERVAL_MS = {
    "1m": 60_000, "3m": 180_000, "5m": 300_000, "15m": 900_000,
    "30m": 1_800_000, "1h": 3_600_000, "2h": 7_200_000,
    "4h": 14_400_000, "1d": 86_400_000,
}


def _download_archive_rows(symbol, interval, period, year, month, day=None):
    """Read a public Binance Vision ZIP archive (monthly or daily)."""
    if period == "monthly":
        filename = f"{symbol}-{interval}-{year}-{month:02d}.zip"
        path = f"data/spot/monthly/klines/{symbol}/{interval}/{filename}"
    else:
        filename = f"{symbol}-{interval}-{year}-{month:02d}-{day:02d}.zip"
        path = f"data/spot/daily/klines/{symbol}/{interval}/{filename}"
    request = Request("https://data.binance.vision/" + path,
                      headers={"User-Agent": "TradeNuro-Research/1.0"})
    with urlopen(request, timeout=45) as response:
        payload = response.read()
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        csv_name = next(name for name in archive.namelist() if name.lower().endswith(".csv"))
        raw = archive.read(csv_name).decode("utf-8")
    rows = []
    for row in csv.reader(io.StringIO(raw)):
        if row and row[0].strip().isdigit():
            # Binance Spot archive timestamps switched to microseconds from 2025-01-01.
            open_time = int(row[0])
            if open_time > 10**14:
                open_time //= 1000
            rows.append([open_time, float(row[1]), float(row[2]),
                         float(row[3]), float(row[4]), float(row[5])])
    return rows


def fetch_history(symbol="BTCUSDT", interval="1h", days=365):
    """Download completed klines; fall back to public Binance Vision archives."""
    if interval not in INTERVAL_MS or days < 2:
        raise ValueError("Unsupported interval or lookback; days must be >= 2.")
    now = datetime.now(timezone.utc)
    end_ms = int(now.timestamp() * 1000)
    start_ms = end_ms - days * 86_400_000

    # Use Binance REST where accessible.
    try:
        rows, cursor = [], start_ms
        while cursor < end_ms:
            params = urlencode({"symbol": symbol, "interval": interval,
                                "startTime": cursor, "endTime": end_ms, "limit": 1000})
            req = Request("https://api.binance.com/api/v3/klines?" + params,
                          headers={"User-Agent": "TradeNuro-Research/1.0"})
            with urlopen(req, timeout=20) as response:
                page = json.loads(response.read().decode("utf-8"))
            if not page:
                break
            rows.extend(page)
            next_cursor = int(page[-1][0]) + INTERVAL_MS[interval]
            if next_cursor <= cursor:
                raise RuntimeError("Binance history pagination did not advance.")
            cursor = next_cursor
            if len(page) < 1000:
                break
            time.sleep(0.15)
        if rows:
            return [[int(r[0]), float(r[1]), float(r[2]), float(r[3]),
                     float(r[4]), float(r[5])] for r in rows
                    if int(r[0]) + INTERVAL_MS[interval] <= end_ms]
    except (HTTPError, URLError, TimeoutError):
        pass

    # Fallback: monthly archives for completed months and daily archives for current month.
    first = datetime.fromtimestamp(start_ms / 1000, timezone.utc).date().replace(day=1)
    previous_month = (now.date().replace(day=1) - timedelta(days=1)).replace(day=1)
    rows = []
    month_cursor = first
    while month_cursor <= previous_month:
        try:
            rows.extend(_download_archive_rows(symbol, interval, "monthly",
                                               month_cursor.year, month_cursor.month))
        except HTTPError as exc:
            if exc.code != 404:
                raise
            # Some monthly bundles may be unpublished; recover that month day-by-day.
            day_cursor = month_cursor
            last_day = monthrange(month_cursor.year, month_cursor.month)[1]
            for day_number in range(1, last_day + 1):
                rows.extend(_download_archive_rows(symbol, interval, "daily",
                                                   month_cursor.year, month_cursor.month,
                                                   day_number))
        month_cursor = (month_cursor.replace(day=28) + timedelta(days=4)).replace(day=1)

    current_month = now.date().replace(day=1)
    day_cursor = max(current_month, datetime.fromtimestamp(start_ms / 1000, timezone.utc).date())
    yesterday = now.date() - timedelta(days=1)
    while day_cursor <= yesterday:
        rows.extend(_download_archive_rows(symbol, interval, "daily",
                                           day_cursor.year, day_cursor.month, day_cursor.day))
        day_cursor += timedelta(days=1)

    unique = {row[0]: row for row in rows if start_ms <= row[0] and
              row[0] + INTERVAL_MS[interval] <= end_ms}
    return [unique[key] for key in sorted(unique)]


def _ema_series(values, period):
    alpha = 2.0 / (period + 1.0)
    out = [float(values[0])]
    for value in values[1:]:
        out.append(alpha * float(value) + (1.0 - alpha) * out[-1])
    return out


def _indicators(candles):
    n = len(candles)
    closes = [c[4] for c in candles]
    volumes = [c[5] for c in candles]
    highs = [c[2] for c in candles]
    lows = [c[3] for c in candles]
    e50, e200 = _ema_series(closes, 50), _ema_series(closes, 200)
    atrs = [None] * n
    trs = [max(highs[i] - lows[i], abs(highs[i] - closes[i-1]),
               abs(lows[i] - closes[i-1])) for i in range(1, n)]
    if len(trs) >= 14:
        current = sum(trs[:14]) / 14.0
        atrs[14] = current
        for i in range(15, n):
            current = (current * 13.0 + trs[i-1]) / 14.0
            atrs[i] = current
    # Rolling windows exclude the signal candle itself.
    prior_high20, prior_low10, prior_vol20 = [None]*n, [None]*n, [None]*n
    for i in range(20, n):
        prior_high20[i] = max(highs[i-20:i])
        prior_vol20[i] = sum(volumes[i-20:i]) / 20.0
    for i in range(10, n):
        prior_low10[i] = min(lows[i-10:i])
    return closes, e50, e200, atrs, prior_high20, prior_low10, prior_vol20


def _signal(i, data, candles):
    closes, e50, e200, atrs, high20, low10, vol20 = data
    if i < 219 or atrs[i] is None:
        return "HOLD", None
    close, volume = closes[i], candles[i][5]
    atr_value = atrs[i]
    atr_pct = atr_value / close if close else 0.0
    trend = e50[i] > e200[i] and close > e200[i]
    volume_ok = vol20[i] is not None and vol20[i] > 0 and volume >= 1.2 * vol20[i]
    volatility_ok = 0.002 <= atr_pct <= 0.035
    if trend and volume_ok and volatility_ok and close > high20[i]:
        return "BUY", atr_value
    if close < low10[i] or close < e50[i]:
        return "EXIT", atr_value
    return "HOLD", atr_value


def _equity(cash, position, mark):
    return cash + (position["qty"] * mark if position else 0.0)


def _fill_price(price, side):
    return price * (1.0 + SLIPPAGE_RATE if side == "buy" else 1.0 - SLIPPAGE_RATE)


def run_backtest(candles, starting_cash=100.0):
    """Return reproducible metrics. Candles: [open_time_ms, open, high, low, close, volume]."""
    if len(candles) < 300:
        raise ValueError("Need at least 300 closed candles for meaningful warm-up.")
    if starting_cash <= 0:
        raise ValueError("Starting cash must be positive.")
    for row in candles:
        if len(row) < 6 or min(row[1:5]) <= 0 or row[5] < 0:
            raise ValueError("Invalid OHLCV candle.")
    data = _indicators(candles)
    cash, position = float(starting_cash), None
    day, day_start_equity, daily_locked = None, float(starting_cash), False
    trades, wins, gross_profit, gross_loss = [], 0.0, 0.0, 0.0
    equity_curve = []
    entry_count = 0

    for i in range(220, len(candles)):
        candle = candles[i]
        open_time, open_price, high, low, close = candle[:5]
        utc_day = datetime.fromtimestamp(open_time / 1000, timezone.utc).date().isoformat()
        if utc_day != day:
            day = utc_day
            day_start_equity = _equity(cash, position, open_price)
            daily_locked = False

        # Signal uses candle i-1, then any market action occurs at candle i open.
        action, signal_atr = _signal(i-1, data, candles)
        had_position_at_open = position is not None
        if position and action == "EXIT":
            exit_fill = _fill_price(open_price, "sell")
            gross = (exit_fill - position["entry_fill"]) * position["qty"]
            exit_fee = exit_fill * position["qty"] * FEE_RATE
            net = gross - exit_fee - position["entry_fee"]
            cash += exit_fill * position["qty"] - exit_fee
            trades.append(net)
            if net > 0: wins += 1
            if net > 0: gross_profit += net
            else: gross_loss += abs(net)
            position = None
        elif position:
            # Conservative intrabar ordering: stop wins if both stop and target trade.
            exit_price = position["stop"] if low <= position["stop"] else (
                position["target"] if high >= position["target"] else None)
            if exit_price is not None:
                exit_fill = _fill_price(exit_price, "sell")
                gross = (exit_fill - position["entry_fill"]) * position["qty"]
                exit_fee = exit_fill * position["qty"] * FEE_RATE
                net = gross - exit_fee - position["entry_fee"]
                cash += exit_fill * position["qty"] - exit_fee
                trades.append(net)
                if net > 0: wins += 1
                if net > 0: gross_profit += net
                else: gross_loss += abs(net)
                position = None

        # Recalculate daily circuit breaker at the current open before new risk.
        if _equity(cash, position, open_price) <= day_start_equity * 0.98:
            daily_locked = True
        # Never exit and re-enter on the same candle.
        if position is None and not had_position_at_open and not daily_locked and action == "BUY" and signal_atr:
            entry_fill = _fill_price(open_price, "buy")
            stop = open_price - 2.0 * signal_atr
            risk_cash = _equity(cash, position, open_price) * 0.005
            qty_risk = risk_cash / (open_price - stop) if open_price > stop else 0.0
            qty_cap = (cash * 0.25) / entry_fill
            qty = min(qty_risk, qty_cap)
            entry_fee = entry_fill * qty * FEE_RATE
            total_cost = entry_fill * qty + entry_fee
            if qty > 0 and total_cost <= cash:
                cash -= total_cost
                position = {"qty": qty, "entry_fill": entry_fill,
                            "entry_fee": entry_fee, "stop": stop,
                            "target": open_price + 4.0 * signal_atr}
                entry_count += 1
                # Entry occurs at this candle's open, so its later range must
                # be checked too. Use stop-first ordering on the entry candle.
                entry_exit = stop if low <= stop else (
                    position["target"] if high >= position["target"] else None)
                if entry_exit is not None:
                    exit_fill = _fill_price(entry_exit, "sell")
                    gross = (exit_fill - position["entry_fill"]) * position["qty"]
                    exit_fee = exit_fill * position["qty"] * FEE_RATE
                    net = gross - exit_fee - position["entry_fee"]
                    cash += exit_fill * position["qty"] - exit_fee
                    trades.append(net)
                    if net > 0: wins += 1
                    if net > 0: gross_profit += net
                    else: gross_loss += abs(net)
                    position = None

        mark_equity = _equity(cash, position, close)
        if mark_equity <= day_start_equity * 0.98:
            daily_locked = True
        equity_curve.append(mark_equity)

    # Liquidate any remaining position at the final close for apples-to-apples results.
    final_close = candles[-1][4]
    if position:
        exit_fill = _fill_price(final_close, "sell")
        gross = (exit_fill - position["entry_fill"]) * position["qty"]
        exit_fee = exit_fill * position["qty"] * FEE_RATE
        net = gross - exit_fee - position["entry_fee"]
        cash += exit_fill * position["qty"] - exit_fee
        trades.append(net)
        if net > 0: wins += 1
        if net > 0: gross_profit += net
        else: gross_loss += abs(net)
        position = None
    final_equity = cash

    # Buy-and-hold benchmark uses the same adverse entry/exit slippage and fees.
    bh_entry = _fill_price(candles[220][1], "buy")
    bh_qty = starting_cash / (bh_entry * (1.0 + FEE_RATE))
    bh_exit = _fill_price(final_close, "sell")
    buy_hold = bh_qty * bh_exit * (1.0 - FEE_RATE)

    peak, max_dd = starting_cash, 0.0
    for value in equity_curve + [final_equity]:
        peak = max(peak, value)
        if peak > 0: max_dd = max(max_dd, (peak - value) / peak)
    count = len(trades)
    return {
        "candles": len(candles), "trades": count, "entries": entry_count,
        "starting_cash_usdt": round(starting_cash, 4),
        "final_equity_usdt": round(final_equity, 4),
        "net_return_pct": round((final_equity / starting_cash - 1) * 100, 3),
        "buy_hold_final_usdt": round(buy_hold, 4),
        "buy_hold_return_pct": round((buy_hold / starting_cash - 1) * 100, 3),
        "max_drawdown_pct": round(max_dd * 100, 3),
        "win_rate_pct": round((wins / count * 100) if count else 0.0, 2),
        "profit_factor": round(gross_profit / gross_loss, 3) if gross_loss else (
            "inf" if gross_profit else 0.0),
        "average_trade_usdt": round(sum(trades) / count, 4) if count else 0.0,
        "fees_and_slippage": "0.10% fee + 0.05% slippage per side",
        "execution": "next candle open; stop-first intrabar; forced final liquidation",
        "live_orders": False,
    }


def walk_forward_report(candles, starting_cash=100.0, train_fraction=0.70):
    """Chronological holdout: test period receives prior candles only as indicator warm-up."""
    if not 0.5 <= train_fraction <= 0.85:
        raise ValueError("train_fraction must be between 0.50 and 0.85.")
    split = int(len(candles) * train_fraction)
    warmup_start = max(0, split - 220)
    if split < 300 or len(candles) - warmup_start < 300:
        return {"available": False, "reason": "not_enough_candles_for_chronological_holdout"}
    train = run_backtest(candles[:split], starting_cash)
    test = run_backtest(candles[warmup_start:], starting_cash)
    return {
        "available": True,
        "train_fraction": train_fraction,
        "train_candles": train["candles"],
        "test_candles_including_warmup": test["candles"],
        "train_net_return_pct": train["net_return_pct"],
        "test_net_return_pct": test["net_return_pct"],
        "test_buy_hold_return_pct": test["buy_hold_return_pct"],
        "test_max_drawdown_pct": test["max_drawdown_pct"],
        "test_trades": test["trades"],
        "test_profit_factor": test["profit_factor"],
        "interpretation": "The final chronological segment is held out from strategy design; warm-up candles are not traded.",
    }


def main():
    parser = argparse.ArgumentParser(description="TradeNuro historical paper backtest")
    parser.add_argument("--symbol", default=SETTINGS.symbol)
    parser.add_argument("--interval", default="1h")
    parser.add_argument("--days", type=int, default=365)
    parser.add_argument("--cash", type=float, default=SETTINGS.starting_cash_usdt)
    parser.add_argument("--output", default="tradenuro_backtest.json")
    args = parser.parse_args()
    candles = fetch_history(args.symbol, args.interval, args.days)
    report = run_backtest(candles, args.cash)
    report["walk_forward"] = walk_forward_report(candles, args.cash)
    report.update({"symbol": args.symbol, "interval": args.interval, "lookback_days": args.days})
    with open(args.output, "w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
