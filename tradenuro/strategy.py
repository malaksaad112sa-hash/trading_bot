"""Closed-candle EMA trend strategy with Wilder RSI confirmation."""
def ema(values, period):
    if period < 1 or len(values) < period:
        raise ValueError("Not enough values for EMA.")
    alpha = 2 / (period + 1)
    result = [float(values[0])]
    for value in values[1:]:
        result.append(alpha * float(value) + (1-alpha) * result[-1])
    return result

def rsi(values, period=14):
    if period < 1 or len(values) <= period:
        raise ValueError("Not enough values for RSI.")
    changes = [float(values[i])-float(values[i-1]) for i in range(1,len(values))]
    gains = [max(x,0.0) for x in changes]
    losses = [max(-x,0.0) for x in changes]
    avg_gain = sum(gains[:period])/period
    avg_loss = sum(losses[:period])/period
    for i in range(period,len(changes)):
        avg_gain = (avg_gain*(period-1)+gains[i])/period
        avg_loss = (avg_loss*(period-1)+losses[i])/period
    if avg_loss == 0:
        return 100.0 if avg_gain else 50.0
    return 100 - 100/(1+avg_gain/avg_loss)

def signal(closed_closes, fast_period=9, slow_period=21, rsi_period=14):
    if len(closed_closes) < max(slow_period+1, rsi_period+1):
        return "HOLD"
    fast, slow = ema(closed_closes,fast_period), ema(closed_closes,slow_period)
    strength = rsi(closed_closes,rsi_period)
    crossed_up = fast[-2] <= slow[-2] and fast[-1] > slow[-1]
    crossed_down = fast[-2] >= slow[-2] and fast[-1] < slow[-1]
    if crossed_up and strength < 40:
        return "BUY"
    if crossed_down and strength > 60:
        return "SELL"
    return "HOLD"
