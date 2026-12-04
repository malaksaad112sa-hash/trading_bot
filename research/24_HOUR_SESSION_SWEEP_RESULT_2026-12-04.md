# TradeNuro 24-hour PKT session sweep — 2026-12-04

## Result: no validated trading hour

The 90-day BTCUSDT comparison ran the unchanged multi-timeframe strategy in all 24 one-hour Asia/Karachi windows. Every window had fewer than 10 closed trades in the chronological 30% holdout. The research code therefore correctly selected no evidence-sufficient candidate.

The 21:00–22:00 PKT window previously tested produced 1 full-period trade, -0.113% net return, and 0 holdout trades. It is not validated.

A few exploratory full-period observations:
- 19:00–20:00: 11 trades, -1.269% net return, 2 holdout trades (-0.843%).
- 13:00–14:00: 9 trades, -0.598% net return, 3 holdout trades (-0.538%).
- 14:00–15:00: 2 trades, +0.283% net return, 0 holdout trades.
- 18:00–19:00: 4 trades, +0.230% net return, 0 holdout trades.
- 05:00–06:00: 4 trades, -0.260% net return, 1 holdout trade (+0.189%).

These tiny samples are not evidence of a durable edge. Do not select the apparently best full-period session; doing so would be overfitting.

## Method

- BTCUSDT, 90 days, all 24 one-hour PKT entry windows.
- Same 1h trend + 15m breakout/pullback + 5m confirmation strategy.
- 0.10% fee + 0.05% adverse slippage per side.
- 0.5% equity risk budget, 25% notional cap, 2% daily loss lock.
- User's daily rule: first net win stops the day; first loss/breakeven permits one final trade; second close stops.
- Chronological 70/30 split; the final 30% is held out.
- At least 10 holdout trades required for the research tool's minimum evidence-screen threshold. This is not a guarantee or a full statistical proof.

## Decision

No session is approved as profitable. Keep TradeNuro paper-only. The strategy itself needs further research and longer out-of-sample observations before any live-capital discussion. No live exchange credentials or order execution are enabled.

The 24-window result is available as the GitHub Actions artifact from the research workflow run dated 2026-12-04.
