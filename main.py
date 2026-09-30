import time, datetime, urllib.request, json
import numpy as np

CONFIG = {
    "pair": "BTCUSDT",
    "interval": "15m",
    "ema_fast": 9,
    "ema_slow": 21,
    "rsi_period": 14,
    "rsi_buy": 35,
    "rsi_sell": 65,
    "risk_pct": 1.0,
    "sl_pct": 1.5,
    "rr_ratio": 2.0,
    "loop_sec": 60,
}

balance = 1000.0
position = None

def get_klines():
    url = f"https://api.binance.com/api/v3/klines?symbol={CONFIG['pair']}&interval={CONFIG['interval']}&limit=100"
    res = urllib.request.urlopen(url)
    data = json.loads(res.read())
    return np.array([float(x[4]) for x in data])

def ema(data, period):
    k = 2 / (period + 1)
    result = [data[0]]
    for price in data[1:]:
        result.append(price * k + result[-1] * (1 - k))
    return np.array(result)

def rsi(closes, period=14):
    deltas = np.diff(closes)
    gains = np.where(deltas > 0, deltas, 0)
    losses = np.where(deltas < 0, -deltas, 0)
    avg_g = np.mean(gains[:period])
    avg_l = np.mean(losses[:period])
    rs_vals = []
    for i in range(period, len(deltas)):
        avg_g = (avg_g*(period-1) + gains[i]) / period
        avg_l = (avg_l*(period-1) + losses[i]) / period
        rs_vals.append(100 - 100/(1 + avg_g/avg_l) if avg_l != 0 else 100)
    return np.array(rs_vals)

def get_signal(closes):
    fast = ema(closes, CONFIG["ema_fast"])
    slow = ema(closes, CONFIG["ema_slow"])
    rsi_vals = rsi(closes, CONFIG["rsi_period"])
    cross_up = fast[-2] <= slow[-2] and fast[-1] > slow[-1]
    cross_dn = fast[-2] >= slow[-2] and fast[-1] < slow[-1]
    rsi_now = rsi_vals[-1]
    if cross_up and rsi_now < CONFIG["rsi_buy"]:
        return "BUY", rsi_now
    if cross_dn and rsi_now > CONFIG["rsi_sell"]:
        return "SELL", rsi_now
    return "HOLD", rsi_now

def calc_size(price):
    risk_amt = balance * (CONFIG["risk_pct"] / 100)
    sl_price = price * (1 - CONFIG["sl_pct"] / 100)
    sl_dist = price - sl_price
    tp_price = price + sl_dist * CONFIG["rr_ratio"]
    qty = round(risk_amt / sl_dist, 6)
    return qty, sl_price, tp_price

def log(msg):
    ts = datetime.datetime.now().strftime("%H:%M:%S")
    print(f"[{ts}] {msg}")

def check_exits(price):
    global balance, position
    if not position:
        return
    if price <= position["sl"]:
        pnl = (price - position["entry"]) * position["qty"]
        balance += position["qty"] * price
        log(f"STOP-LOSS @ ${price:,.2f} | PnL ${pnl:+.2f}")
        log(f"Balance: ${balance:.2f}")
        position = None
    elif price >= position["tp"]:
        pnl = (price - position["entry"]) * position["qty"]
        balance += position["qty"] * price
        log(f"TAKE-PROFIT @ ${price:,.2f} | PnL ${pnl:+.2f}")
        log(f"Balance: ${balance:.2f}")
        position = None
def trade(signal, price):
    global balance, position
    if signal == "BUY" and not position:
        qty, sl, tp = calc_size(price)
        balance -= qty * price
        position = {"entry": price, "qty": qty, "sl": sl, "tp": tp}
        log(f"BUY {qty} BTC @ ${price:,.2f}")
        log(f"SL=${sl:,.2f} | TP=${tp:,.2f}")
    elif signal == "SELL" and position:
        pnl = (price - position["entry"]) * position["qty"]
        balance += position["qty"] * price
        log(f"SELL @ ${price:,.2f} | PnL ${pnl:+.2f}")
        log(f"Balance: ${balance:.2f}")
        position = None

log("Bot started — PAPER mode")
log(f"Pair: {CONFIG['pair']} | Balance: ${balance:.2f}")
log("----------------------------------------")

while True:
    try:
        closes = get_klines()
        price = closes[-1]
        signal, rsi_v = get_signal(closes)
        log(f"${price:,.2f} | RSI {rsi_v:.1f} | {signal}")
        check_exits(price)
        trade(signal, price)
    except Exception as e:
        log(f"Error: {e}")
    time.sleep(CONFIG["loop_sec"])
    time.sleep(CONFIG["loop_sec"])

import json
import numpy as np

CONFIG = {
    "pair": "BTCUSDT",
    "interval": "15m",
    "ema_fast": 9,
    "ema_slow": 21,
    "rsi_period": 14,
    "rsi_buy": 35,
    "rsi_sell": 65,
    "risk_pct": 1.0,
    "sl_pct": 1.5,
    "rr_ratio": 2.0,
    "loop_sec": 60,
}
CONFIG = {
    "pair": "BTCUSDT",
    "interval": "15m",
    "ema_fast": 9,
    "ema_slow": 21,
    "rsi_period": 14,
    "rsi_buy": 35,
    "rsi_sell": 65,
    "risk_pct": 1.0,
    "sl_pct": 1.5,
    "rr_ratio": 2.0,
    "loop_sec": 60,
}

balance = 1000.0
position = None

def get_klines():
    url = f"https://api.binance.com/api/v3/klines?symbol={CONFIG['pair']}&interval={CONFIG['interval']}&limit=100"
    res = urllib.request.urlopen(url)
    data = json.loads(res.read())
    return np.array([float(x[4]) for x in data])

def ema(data, period):
    k = 2 / (period + 1)
    result = [data[0]]
    for price in data[1:]:
        result.append(price * k + result[-1] * (1 - k))
    return np.array(result)

def rsi(closes, period=14):
    deltas = np.diff(closes)
    gains = np.where(deltas > 0, deltas, 0)
    losses = np.where(deltas < 0, -deltas, 0)
    avg_g = np.mean(gains[:period])
    avg_l = np.mean(losses[:period])
    rs_vals = []
    for i in range(period, len(deltas)):
        avg_g = (avg_g*(period-1) + gains[i]) / period
        avg_l = (avg_l*(period-1) + losses[i]) / period
        rs_vals.append(100 - 100/(1 + avg_g/avg_l) if avg_l != 0 else 100)
    return np.array(rs_vals)

def get_signal(closes):
    fast = ema(closes, CONFIG["ema_fast"])
    slow = ema(closes, CONFIG["ema_slow"])
    rsi_vals = rsi(closes, CONFIG["rsi_period"])
    cross_up = fast[-2] <= slow[-2] and fast[-1] > slow[-1]
    cross_dn = fast[-2] >= slow[-2] and fast[-1] < slow[-1]
    rsi_now = rsi_vals[-1]
    if cross_up and rsi_now < CONFIG["rsi_buy"]:
        return "BUY", rsi_now
    if cross_dn and rsi_now > CONFIG["rsi_sell"]:
        return "SELL", rsi_now
    return "HOLD", rsi_now

def calc_size(price):
    risk_amt = balance * (CONFIG["risk_pct"] / 100)
    sl_price = price * (1 - CONFIG["sl_pct"] / 100)
    sl_dist = price - sl_price
    tp_price = price + sl_dist * CONFIG["rr_ratio"]
    qty = round(risk_amt / sl_dist, 6)
    return qty, sl_price, tp_price

def log(msg):
    ts = datetime.datetime.now().strftime("%H:%M:%S")
    print(f"[{ts}] {msg}")

def check_exits(price):
    global balance, position
    if not position:
        return
    if price <= position["sl"]:
        pnl = (price - position["entry"]) * position["qty"]
        balance += position["qty"] * price
        log(f"STOP-LOSS @ ${price:,.2f} | PnL ${pnl:+.2f}")
        log(f"Balance: ${balance:.2f}")
        position = None
    elif price >= position["tp"]:
        pnl = (price - position["entry"]) * position["qty"]
        balance += position["qty"] * price
        log(f"TAKE-PROFIT @ ${price:,.2f} | PnL ${pnl:+.2f}")
        log(f"Balance: ${balance:.2f}")
        position = None

def trade(signal, price):
    global balance, position
    if signal == "BUY" and not position:
        qty, sl, tp = calc_size(price)
        balance -= qty * price
        position = {"entry": price, "qty": qty, "sl": sl, "tp": tp}
        log(f"BUY {qty} BTC @ ${price:,.2f}")
        log(f"SL=${sl:,.2f} | TP=${tp:,.2f}")
    elif signal == "SELL" and position:
        pnl = (price - position["entry"]) * position["qty"]
        balance += position["qty"] * price
        log(f"SELL @ ${price:,.2f} | PnL ${pnl:+.2f}")
        log(f"Balance: ${balance:.2f}")
        position = None

log("Bot started — PAPER mode")
log(f"Pair: {CONFIG['pair']} | Balance: ${balance:.2f}")
log("----------------------------------------")

while True:
    try:
        closes = get_klines()
        price = closes[-1]
        signal, rsi_v = get_signal(closes)
        log(f"${price:,.2f} | RSI {rsi_v:.1f} | {signal}")
        check_exits(price)
        trade(signal, price)
    except Exception as e:
        log(f"Error: {e}")
    time.sleep(CONFIG["loop_sec"])      
