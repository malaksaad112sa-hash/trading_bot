# TradeNuro AI — research and paper-only foundation

## Current milestone
- Adaptive BTC Spot research strategy: EMA trend regime + 20-candle breakout + volume confirmation + ATR volatility filter.
- Persistent paper engine; no authenticated API or real order placement.
- Historical backtester: public Binance Spot candles, next-open execution, fees, adverse slippage, conservative stop-first handling, daily loss circuit breaker, and buy-and-hold benchmark.
- CI runs unit tests on the isolated `foundation/testnet-first` branch.

## Run a historical test
From the repository root (Python 3.10+):

```bash
python -m tradenuro.backtest --symbol BTCUSDT --interval 1h --days 365 --cash 100
```

The command downloads public klines (no API key), ignores any still-open candle, and writes `tradenuro_backtest.json`. The report includes a chronological 70/30 train/holdout split when enough data is available; the test segment includes 220 earlier candles only for indicator warm-up, not trading.
For a shorter-timeframe stress test, use `--interval 15m --days 90`.

## Execution assumptions
- Signals use completed candles and execute at the following candle open.
- Fee assumption: 0.10% per side; slippage assumption: 0.05% adverse per side.
- If stop and target are both touched in one candle, stop is assumed first.
- Any open position is liquidated at the final close for reporting.
- Buy-and-hold uses the same fee and slippage assumptions.
- These are assumptions, not a promise of actual fills or profitability.

## Safety
- Paper mode is mandatory. No API keys, authenticated endpoints, or live order methods are included.
- The default live-paper polling interval is 1h to reduce noise and unnecessary trading; 15m can be selected for stress testing.\n- Risk defaults remain capped at 0.5% equity per trade, 2% daily loss, and 25% notional.
- A backtest is not proof of future performance. Inspect out-of-sample and multiple market regimes before considering any execution upgrade.
