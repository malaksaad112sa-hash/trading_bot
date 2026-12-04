"""Safe starter: reports signals only. It cannot submit exchange orders."""
import json
import time
from urllib.request import Request, urlopen
from .config import SETTINGS
from .strategy import signal

BINANCE_URL = "https://api.binance.com/api/v3/klines"

def fetch_closed_closes():
    query = f"?symbol={SETTINGS.symbol}&interval={SETTINGS.interval}&limit=100"
    request = Request(BINANCE_URL + query, headers={"User-Agent":"TradeNuroAI/0.1"})
    with urlopen(request, timeout=10) as response:
        candles = json.loads(response.read().decode("utf-8"))
    now_ms = int(time.time()*1000)
    closed = [c for c in candles if int(c[6]) < now_ms]
    if len(closed) < 60:
        raise RuntimeError("Insufficient closed candles.")
    return [float(c[4]) for c in closed]

def main():
    SETTINGS.validate()
    print("TradeNuro AI | SIGNAL-ONLY PAPER FOUNDATION")
    print(f"Symbol={SETTINGS.symbol} | interval={SETTINGS.interval}")
    print("No order execution module exists. Live trading is locked.")
    while True:
        try:
            closes = fetch_closed_closes()
            print(f"Signal: {signal(closes)} | last closed price: {closes[-1]:.2f}")
        except Exception as exc:
            print(f"Data/signal error (no trade taken): {exc}")
        time.sleep(60)

if __name__ == "__main__":
    main()
