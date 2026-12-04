# TradeNuro: 24-hour PKT session comparison

Date: 2026-12-04

## Objective

Evaluate the existing BTCUSDT multi-timeframe paper strategy across every one-hour entry window in Asia/Karachi. The strategy, fees, slippage, risk sizing, daily loss lock, and daily one-win/two-trade policy remain unchanged. Only the eligible entry hour changes.

## Method

- Symbol: BTCUSDT
- Historical lookback: 90 days
- Entry windows: 00:00–01:00 through 23:00–00:00 PKT
- Signal: completed 5-minute candle; simulated entry at the next 5-minute open
- Context: 15-minute and 1-hour indicators
- Costs: 0.10% fee and 0.05% adverse slippage per side
- Risk: 0.5% equity risk budget, 25% notional cap, 2% daily loss lock
- Daily policy: first net win stops the day; after first loss/breakeven, one final trade is permitted; second close stops
- Validation: chronological 70/30 split; the final 30% is held out from session selection

## Interpretation guardrails

- A session is not considered evidence-sufficient unless it has at least 10 closed trades in the chronological holdout. This is a minimum screening threshold, not proof of profitability.
- A high full-period return with few trades is not a valid reason to select a session.
- Do not tune parameters using holdout results.
- If no session meets the evidence threshold, report that no hour is validated and collect more data or revisit strategy frequency separately.
- This comparison is exploratory research, not a live-trading authorization.

## Automation

The GitHub Actions workflow `.github/workflows/tradenuro-day-backtest.yml` produces `tradenuro_hourly_session_comparison.json` as a downloadable workflow artifact. The 24-window run must complete before interpreting or selecting a candidate.

## Safety

Paper-only. No exchange API keys, order endpoints, or live trading are enabled. The separate scheduled paper scanner also fails closed when its latest completed 5-minute candle is more than 15 minutes stale.
