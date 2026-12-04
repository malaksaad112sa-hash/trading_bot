# TradeNuro AI — research and paper-only foundation

## Current milestone
- Multi-setup intraday signal engine: 1h trend regime, 15m breakout/EMA20 pullback, and 5m confirmation.
- Higher-timeframe candles are filtered by close time to prevent look-ahead from unfinished 15m/1h candles.
- Existing adaptive BTC Spot research strategy, persistent paper engine, and historical backtester remain available.
- CI runs unit tests on the isolated `foundation/testnet-first` branch.

## Intraday strategy rules
- **Regime:** 1h EMA20 must be above EMA50 and price above EMA50.
- **Setups:** 15m 20-candle high breakout with 1.3x volume, or EMA20 pullback/reclaim with at least average volume.
- **Confirmation:** latest closed 5m close must exceed the prior three closed 5m highs.
- **Volatility:** 15m ATR fraction must be between 0.15% and 2.0%.
- **Exit context:** loss of 1h trend or 15m EMA20 can signal EXIT. Protective stop/target and daily loss lock belong to the execution/risk layer.
- Long-only Binance Spot; no leverage and no short selling.

## Important status
This milestone adds and tests a signal engine. It does **not** yet connect that signal engine to the persistent paper executor or produce performance evidence. Do not infer profitability from unit tests. The next milestone is a multi-timeframe historical simulator with next-bar fills, fees, slippage, stop-first intrabar handling, daily risk limits, and chronological holdout validation.

## Run tests
```bash
python -m unittest discover -s tests -v
```

## Safety
- Paper mode is mandatory. No API keys, authenticated endpoints, or live order methods are included.
- Risk defaults remain capped at 0.5% equity per trade, 2% daily loss, and 25% notional.
- Live trading remains disabled. Backtests and paper results do not guarantee future performance.
