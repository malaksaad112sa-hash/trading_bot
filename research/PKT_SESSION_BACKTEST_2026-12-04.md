# TradeNuro 21:00–22:00 PKT session backtest

**Run date:** 2026-12-04  
**Symbol:** BTCUSDT Spot  
**Lookback:** 90 days  
**Mode:** Historical simulation only; no live orders  
**Entry session:** 21:00–22:00 Asia/Karachi (UTC+05:00)  
**Daily policy:** Stop after a first net win; after a first loss or breakeven allow one final entry; stop after the second trade closes.

## Results

| Metric | Result |
|---|---:|
| 5m candles | 25,694 |
| 15m candles | 8,756 |
| 1h candles | 2,261 |
| Entries / closed trades | 1 / 1 |
| Starting equity | 100.00 USDT |
| Final equity | 99.8869 USDT |
| Net strategy return | -0.113% |
| Maximum drawdown | 0.147% |
| Win rate | 0% |
| Profit factor | 0.000 |
| Buy-and-hold return over same period | -34.086% |
| Entries confirmed inside session | true |

## Chronological holdout

- Training segment (first 70%): -0.113%, one closed trade.
- Final 30% holdout: zero trades; no return evidence for the strategy in that segment.
- The holdout is therefore **not sufficient to validate** the session or establish an edge.

## Interpretation

This run confirms the simulator enforces the chosen PKT entry window and daily trade policy. It does **not** establish that 21:00–22:00 PKT is profitable or optimal. One closed trade over 90 days is far too small a sample for a reliable conclusion. The lower buy-and-hold result reflects a sharply negative BTC period and must not be treated as proof of strategy superiority.

**Decision:** Keep TradeNuro paper-only. Do not enable live execution or increase risk based on this result. Gather a larger sample and evaluate out-of-sample performance before considering any deployment.

The simulator models 0.10% fee and 0.05% adverse slippage per side, 0.5% risk budget, 25% notional cap, 2% daily loss lock, next-5m-open execution, stop-first intrabar handling, and Pakistan-local daily reset.
