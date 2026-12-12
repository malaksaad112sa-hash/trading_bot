# TradeNuro daily trade rules

TradeNuro remains paper-only. The daily policy is:

1. The entry window is **21:00–22:00 Pakistan Standard Time (Asia/Karachi)**.
2. A new entry is permitted only when a completed 5-minute signal candle closes inside that window.
3. A first trade that closes with positive net P&L ends trading for that Pakistan-local calendar day.
4. A first trade that closes with strictly negative net P&L permits one final entry, provided it is still within the entry window.
5. After the second entry closes, no further entries are permitted that day, regardless of outcome.
6. Open paper positions continue to be monitored for stop-loss and strategy exits outside the entry window; the window restricts entries, not risk management.
7. Daily counters and the existing 2% equity-loss lock reset at Pakistan-local midnight. The 2% daily equity-loss lock and kill switch override the entry policy.

This policy limits entries; it does not guarantee profitability or recovery after a loss. Live order execution remains disabled. Market activity patterns do not establish that this hour is optimal; it is an initial test window and must be evaluated with out-of-sample backtests before any real-money consideration.


Session boundaries use the Asia/Karachi time zone (UTC+05:00); the end boundary is exclusive, so no new signal candle closing at or after 22:00 PKT can open a position.
