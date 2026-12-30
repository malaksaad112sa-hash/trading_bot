# TradeNuro AI — paper-only research foundation

## Current milestone: multi-timeframe day-trading research

Latest 90-day BTCUSDT test: 68 trades, final equity 95.096 USDT from 100 (-4.904%), max drawdown 5.614%, win rate 25%, profit factor 0.388. The chronological holdout returned -1.73% across 11 trades with 0.097 profit factor. This is not approved for live trading; relative outperformance in a falling market is not proof of positive expectancy.

## Continuous live-market paper service
- GitHub Actions scanner persists its paper account JSON and health report on the separate `tradenuro-paper-state` branch; missing or invalid state fails closed instead of resetting the account. The workflow requires repository contents write permission and saves state only after a successful scan.
- GitHub scheduled runs execute only from the default branch; feature-branch push runs validate the workflow but do not activate the recurring schedule. Review PR #3 before merging.
- Run `python -m tradenuro.day_paper_service`; uses public Binance market-data endpoints only, no API keys or order endpoints.
- Polls closed 1h/15m/5m candles and a public ticker. Simulated fills use the ticker after a newly closed 5m signal.
- 100 USDT virtual cash, 0.5% risk budget, 25% notional cap, 2% daily loss lock, 0.10% fee and 0.05% adverse slippage per side.
- Atomic persistent state, duplicate-candle protection, bounded retry backoff, heartbeat, UTC rollover close, stop-first intrabar handling.
- Kill switch: `TRADENURO_KILL_SWITCH=1` or create configured kill-switch file. Blocks new entries while managing open paper exits.
- Docker: `docker compose -f docker-compose.paper.yml up -d --build`; deployment notes in `deploy/PAPER_SERVICE.md`.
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

## Paper execution lifecycle research component
- `tradenuro/paper_execution.py` is an isolated, deterministic paper order/position lifecycle module inspired by Hummingbot architecture; no upstream source was copied.
- Tracks pending, partial, filled, cancelled and rejected paper orders; aggregates partial fills at weighted-average prices; allocates entry fees proportionally on partial exits; and ignores duplicate fill-event IDs.
- Includes a time-exit predicate and conservative stop-first collision resolution.
- Includes versioned JSON-compatible snapshots and fail-closed restoration checks for orders, positions, realized PnL, and processed fill-event IDs; restart tests cover partial entry/exit fills and duplicate-event recovery.
- Tests: `tests/test_paper_execution.py`.
- This module is not yet integrated into the running paper service. The existing service remains the active paper engine until integration and restart-recovery tests are complete.

## Tests
```bash
python -m unittest discover -s tests -v
```

## Safety
- Paper mode is mandatory. No API keys, authenticated endpoints, or live order methods are included in this milestone.
- Risk budget is 0.5% equity per trade; max notional 25%; daily loss lock 2%.
- Live trading remains disabled. Backtests and paper results do not guarantee future performance.


## User-selected daily execution rules (paper-only)
- Daily cap: up to 30 entries per Pakistan calendar day. This is a maximum, not a target or quota; the strategy must still produce a valid setup. The first trade's outcome no longer blocks later valid entries.
- Session: exactly one configurable 60-minute window in Pakistan Standard Time (PKT, UTC+5), set with `TRADENURO_SESSION_START_PK=HH:MM`. The service fails closed and will not open new positions if this variable is missing or invalid. Existing paper positions continue to be managed outside the entry window; daily rollover uses Pakistan midnight.
- Frequency constraint: because decisions use closed 5-minute candles and the session is one hour, there are at most 12 decision points in the session. Actual entries will usually be fewer because a position must close before another can open. Reaching 20–30 trades would require a longer session and/or a faster, separately validated execution timeframe.
- Safety remains unchanged: 0.5% equity risk budget per trade, 25% notional cap, 2% daily loss lock, kill switch, and paper-only execution.
- Tests: `tests/test_day_paper_service.py` covers the 30-entry cap, outcome-independent re-entry, the one-hour session boundary, fail-closed behavior, and PKT day boundary.
