# TradeNuro AI — paper-only research foundation

## Current milestone: multi-timeframe day-trading research
- Independent long-only Spot strategy: 1h trend regime, 15m breakout/EMA20 pullback, and 5m confirmation.
- The strategy filters higher-timeframe candles by close time; unfinished candles cannot influence a signal.
- Historical simulator: `python -m tradenuro.day_backtest --symbol BTCUSDT --days 90 --cash 100`.
- Simulator uses next-5m-open fills, 0.10% fees and 0.05% adverse slippage per side, ATR stop at 2x, 2R target, conservative stop-first intrabar handling, daily loss lock and UTC end-of-day liquidation.
- Chronological 70/30 holdout report uses 60 hours of prior data for indicators only; warm-up candles are not traded.
- GitHub Actions stores the JSON report as `tradenuro-day-backtest-report`.

## Strategy rules
- **1h regime:** EMA20 above EMA50 and price above EMA50.
- **15m setups:** 20-candle high breakout with 1.3x volume, or EMA20 pullback/reclaim with at least average volume.
- **5m confirmation:** close above the previous three 5m highs.
- **Volatility:** 15m ATR/price between 0.15% and 2%.
- Long-only; no leverage, no shorting, no overnight positions.

## Research interpretation
Passing unit tests validates software behavior, not profitability. Evaluate the held-out segment after realistic costs. A strategy should not advance if holdout results are negative after costs, materially underperform buy-and-hold without a drawdown benefit, have too few trades for inference, or show unstable profit factor. No optimization on the holdout segment.

## Tests
```bash
python -m unittest discover -s tests -v
```

## Safety
- Paper mode is mandatory. No API keys, authenticated endpoints, or live order methods are included in this milestone.
- Risk budget is 0.5% equity per trade; max notional 25%; daily loss lock 2%.
- Live trading remains disabled. Backtests and paper results do not guarantee future performance.
