"""Public Binance spot candle feed; excludes the currently forming candle."""
import json,time
from urllib.request import Request,urlopen
from .config import SETTINGS

def fetch_candles(limit=300):
    url=(f"https://api.binance.com/api/v3/klines?symbol={SETTINGS.symbol}"
         f"&interval={SETTINGS.interval}&limit={limit}")
    req=Request(url,headers={"User-Agent":"TradeNuroAI/0.2"})
    with urlopen(req,timeout=12) as response:
        raw=json.loads(response.read().decode())
    now=int(time.time()*1000)
    closed=[c for c in raw if int(c[6])<now]
    return [[int(c[0]),float(c[1]),float(c[2]),float(c[3]),
             float(c[4]),float(c[5])] for c in closed]
