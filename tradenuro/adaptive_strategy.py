"""Regime-adaptive long-only strategy: trend + Donchian breakout + volume + ATR."""
from .strategy import ema

def atr(candles, period=14):
    if len(candles) < period + 1:
        raise ValueError("Not enough candles for ATR")
    trs=[]
    for i in range(1,len(candles)):
        high,low,prev_close=candles[i][2],candles[i][3],candles[i-1][4]
        trs.append(max(high-low,abs(high-prev_close),abs(low-prev_close)))
    value=sum(trs[:period])/period
    for tr in trs[period:]:
        value=(value*(period-1)+tr)/period
    return value

def evaluate(candles):
    """Candles are closed [open_time, open, high, low, close, volume]."""
    if len(candles)<220:
        return {"action":"HOLD","reason":"need_220_closed_candles"}
    closes=[c[4] for c in candles]
    volumes=[c[5] for c in candles]
    last=candles[-1]
    e50,e200=ema(closes,50)[-1],ema(closes,200)[-1]
    a=atr(candles)
    atr_pct=a/last[4]
    prior=candles[-21:-1]
    breakout=max(c[2] for c in prior)
    exit_floor=min(c[3] for c in candles[-11:-1])
    vol_avg=sum(volumes[-21:-1])/20
    trend=e50>e200 and last[4]>e200
    volume_ok=vol_avg>0 and last[5]>=1.2*vol_avg
    volatility_ok=0.002 <= atr_pct <= 0.035
    if trend and volume_ok and volatility_ok and last[4]>breakout:
        return {"action":"BUY","reason":"trend_breakout_volume_confirmed","atr":a}
    if last[4]<exit_floor or last[4]<e50:
        return {"action":"EXIT","reason":"trend_or_channel_exit","atr":a}
    return {"action":"HOLD","reason":"no_confirmed_setup","atr":a}
