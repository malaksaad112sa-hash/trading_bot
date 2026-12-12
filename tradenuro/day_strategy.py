"""Multi-setup intraday signal engine; closed candles only, long-only Spot."""
import math
from .adaptive_strategy import atr
from .strategy import ema

INTERVAL_MS = {"5m": 300_000, "15m": 900_000, "1h": 3_600_000}


def _closed_asof(candles, interval_ms, decision_ms):
    """Keep only candles whose close time is at or before decision_ms."""
    return [c for c in candles if int(c[0]) + interval_ms <= decision_ms]


def _valid(candles):
    if not candles:
        return False
    previous = None
    for row in candles:
        if len(row) < 6:
            return False
        try:
            o, h, low, close, volume = (float(x) for x in row[1:6])
            timestamp = int(row[0])
        except (TypeError, ValueError):
            return False
        if not all(math.isfinite(x) for x in (o, h, low, close, volume)):
            return False
        if min(o, h, low, close) <= 0 or volume < 0:
            return False
        if h < max(o, low, close) or low > min(o, h, close):
            return False
        if previous is not None and timestamp <= previous:
            return False
        previous = timestamp
    return True


def evaluate_day_setup(hourly, fifteen_minute, five_minute):
    """Return BUY/EXIT/HOLD using 1h regime, 15m setup and 5m confirmation.

    Input rows are Binance-style [open_time_ms, open, high, low, close, volume].
    The decision is made after the latest 5m candle closes. Higher-timeframe
    candles that have not closed by then are discarded to prevent look-ahead.
    """
    if not all(_valid(x) for x in (hourly, fifteen_minute, five_minute)):
        return {"action": "HOLD", "reason": "invalid_or_unsorted_candles"}

    decision_ms = int(five_minute[-1][0]) + INTERVAL_MS["5m"]
    h1 = _closed_asof(hourly, INTERVAL_MS["1h"], decision_ms)
    m15 = _closed_asof(fifteen_minute, INTERVAL_MS["15m"], decision_ms)
    m5 = _closed_asof(five_minute, INTERVAL_MS["5m"], decision_ms)
    if len(h1) < 55 or len(m15) < 25 or len(m5) < 20:
        return {"action": "HOLD", "reason": "insufficient_closed_multitimeframe_history"}

    h_closes = [float(c[4]) for c in h1]
    m15_closes = [float(c[4]) for c in m15]
    m5_closes = [float(c[4]) for c in m5]
    trend_fast, trend_slow = ema(h_closes, 20)[-1], ema(h_closes, 50)[-1]
    if trend_fast <= trend_slow or h_closes[-1] <= trend_slow:
        if m15_closes[-1] < ema(m15_closes, 20)[-1]:
            return {"action": "EXIT", "reason": "hourly_trend_lost"}
        return {"action": "HOLD", "reason": "hourly_trend_not_bullish"}

    last15 = m15[-1]
    prior15 = m15[-21:-1]
    prior_high = max(float(c[2]) for c in prior15)
    average_volume = sum(float(c[5]) for c in prior15) / len(prior15)
    atr15 = atr(m15, 14)
    atr_fraction = atr15 / m15_closes[-1]
    volatility_ok = 0.0015 <= atr_fraction <= 0.02
    breakout = (m15_closes[-1] > prior_high and average_volume > 0
                and float(last15[5]) >= 1.3 * average_volume)
    ema20 = ema(m15_closes, 20)[-1]
    pullback = (float(last15[3]) <= ema20 * 1.002
                and m15_closes[-1] > ema20
                and m15_closes[-1] > float(m15[-2][2])
                and average_volume > 0
                and float(last15[5]) >= average_volume)

    last5 = m5[-1]
    micro_high = max(float(c[2]) for c in m5[-4:-1])
    confirm = m5_closes[-1] > micro_high
    if volatility_ok and confirm and (breakout or pullback):
        setup = "breakout_volume" if breakout else "ema20_pullback"
        return {"action": "BUY", "reason": setup + "_confirmed",
                "setup": setup, "atr": atr15, "decision_time_ms": decision_ms}

    if m15_closes[-1] < ema20:
        return {"action": "EXIT", "reason": "15m_ema20_lost", "atr": atr15}
    return {"action": "HOLD", "reason": "no_confirmed_intraday_setup",
            "atr": atr15}
