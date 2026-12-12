"""Compare intraday signal families under the identical TradeNuro execution/risk model.

Research only. Each family is evaluated on the same closed-candle data, PKT
session, daily attempt rule, sizing, stop/target, fees, slippage and holdout.
No family is promoted automatically and this module never places orders.
"""
import argparse
import json

from . import day_backtest
from .adaptive_strategy import atr
from .backtest import fetch_history
from .strategy import ema, rsi


def _trend_regime(hourly):
    if len(hourly) < 55:
        return False
    closes = [float(c[4]) for c in hourly]
    fast, slow = ema(closes, 20)[-1], ema(closes, 50)[-1]
    return fast > slow and closes[-1] > slow


def trend_following(hourly, m15, m5):
    """EMA 9/21 crossover on 5m, RSI confirmation and bullish 1h regime."""
    if len(m5) < 22 or len(hourly) < 55:
        return {"action": "HOLD", "reason": "insufficient_history"}
    closes = [float(c[4]) for c in m5]
    fast, slow = ema(closes, 9), ema(closes, 21)
    strength = rsi(closes, 14)
    if not _trend_regime(hourly):
        return {"action": "EXIT" if fast[-1] < slow[-1] else "HOLD",
                "reason": "hourly_regime_not_bullish"}
    if fast[-2] <= slow[-2] and fast[-1] > slow[-1] and 45 <= strength <= 70:
        a = atr(m15, 14) if len(m15) >= 15 else 0.0
        return {"action": "BUY", "reason": "ema_9_21_rsi_confirmed", "atr": a}
    if fast[-1] < slow[-1]:
        return {"action": "EXIT", "reason": "ema_9_below_21"}
    return {"action": "HOLD", "reason": "no_ema_cross"}


def breakout(hourly, m15, m5):
    """15m Donchian-20 breakout with relative volume, 1h regime and 5m confirmation."""
    if len(m15) < 22 or len(m5) < 4:
        return {"action": "HOLD", "reason": "insufficient_history"}
    closes = [float(c[4]) for c in m15]
    prior = m15[-21:-1]
    prior_high = max(float(c[2]) for c in prior)
    average_volume = sum(float(c[5]) for c in prior) / len(prior)
    a = atr(m15, 14)
    volatility = a / closes[-1] if closes[-1] else 0.0
    micro_high = max(float(c[2]) for c in m5[-4:-1])
    confirmed = float(m5[-1][4]) > micro_high
    if closes[-1] < ema(closes, 20)[-1]:
        return {"action": "EXIT", "reason": "15m_ema20_lost", "atr": a}
    if (_trend_regime(hourly) and closes[-1] > prior_high and average_volume > 0
            and float(m15[-1][5]) >= 1.2 * average_volume
            and 0.0015 <= volatility <= 0.02 and confirmed):
        return {"action": "BUY", "reason": "donchian20_volume_breakout", "atr": a}
    return {"action": "HOLD", "reason": "no_confirmed_breakout", "atr": a}


def pullback(hourly, m15, m5):
    """Bullish 1h regime, 15m EMA20 retest/reclaim and 5m momentum confirmation."""
    if len(m15) < 22 or len(m5) < 4 or len(hourly) < 55:
        return {"action": "HOLD", "reason": "insufficient_history"}
    closes = [float(c[4]) for c in m15]
    ema20 = ema(closes, 20)[-1]
    a = atr(m15, 14)
    last = m15[-1]
    prior_micro_high = max(float(c[2]) for c in m5[-4:-1])
    retest = float(last[3]) <= ema20 * 1.002 and closes[-1] > ema20
    confirmed = float(m5[-1][4]) > prior_micro_high
    if closes[-1] < ema20:
        return {"action": "EXIT", "reason": "15m_ema20_lost", "atr": a}
    if (_trend_regime(hourly) and retest and confirmed
            and 0.0015 <= a / closes[-1] <= 0.02):
        return {"action": "BUY", "reason": "ema20_pullback_reclaim", "atr": a}
    return {"action": "HOLD", "reason": "no_confirmed_pullback", "atr": a}


FAMILIES = {
    "baseline": day_backtest.evaluate_day_setup,
    "trend": trend_following,
    "breakout": breakout,
    "pullback": pullback,
}


def compare_families(hourly, fifteen_minute, five_minute, starting_cash=100.0):
    """Run all families sequentially with exactly the same simulator assumptions."""
    original = day_backtest.evaluate_day_setup
    reports = {}
    try:
        for name, evaluator in FAMILIES.items():
            day_backtest.evaluate_day_setup = evaluator
            full = day_backtest.run_day_backtest(
                hourly, fifteen_minute, five_minute, starting_cash
            )
            holdout = day_backtest.walk_forward_day_report(
                hourly, fifteen_minute, five_minute, starting_cash
            )
            reports[name] = {
                "full_sample": full,
                "chronological_holdout": holdout,
            }
    finally:
        day_backtest.evaluate_day_setup = original
    return {
        "research_only": True,
        "live_orders": False,
        "comparison_controls": {
            "same_market_data": True,
            "same_execution_and_risk_model": True,
            "same_costs": "0.10% fee + 0.05% adverse slippage per side",
            "same_session": "21:00–22:00 PKT",
            "same_daily_attempt_rule": "second entry only after first closes at net loss; max two",
            "same_holdout": "chronological final 30%",
        },
        "families": reports,
        "selection_warning": (
            "Do not select a winner from full-sample return. Require adequate trade count, "
            "positive net holdout after costs, acceptable drawdown, and stability across "
            "multiple market regimes before any further paper evaluation."
        ),
    }


def main():
    parser = argparse.ArgumentParser(description="TradeNuro strategy-family comparison (paper research)")
    parser.add_argument("--symbol", default="BTCUSDT")
    parser.add_argument("--days", type=int, default=180)
    parser.add_argument("--cash", type=float, default=100.0)
    parser.add_argument("--output", default="tradenuro_strategy_comparison.json")
    args = parser.parse_args()
    if args.days < 90:
        raise ValueError("Use at least 90 days for a first strategy-family comparison.")
    hourly = fetch_history(args.symbol, "1h", args.days + 5)
    fifteen = fetch_history(args.symbol, "15m", args.days + 2)
    five = fetch_history(args.symbol, "5m", args.days)
    report = compare_families(hourly, fifteen, five, args.cash)
    report.update({"symbol": args.symbol, "lookback_days": args.days,
                   "starting_cash_usdt": args.cash})
    with open(args.output, "w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
