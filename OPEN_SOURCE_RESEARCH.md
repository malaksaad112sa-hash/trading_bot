# Open-source trading system research and reuse audit

Date: 2026-12-30
Target: TradeNuro AI, branch `foundation/testnet-first`
Scope: BTCUSDT Spot, paper-only research. No live orders.

## Executive decision

Use upstream projects as engineering references and test harnesses, not as proof of profitability.

- **Hummingbot** (`hummingbot/hummingbot`) is Apache-2.0. It is the preferred source for studying reusable execution architecture: connector abstraction, controller separation, order lifecycle management, and position executors with triple-barrier risk controls. If source files are copied or modified, retain the Apache 2.0 licence, copyright notices, NOTICE attributions where applicable, and mark modified files.
- **Freqtrade** (`freqtrade/freqtrade`) is GPL-3.0. Use it initially as a separate research/backtesting/dry-run application and compare results with TradeNuro. Do not copy its implementation into this repository unless we deliberately accept and satisfy GPL obligations for the resulting distribution. Strategy concepts and independently written interfaces are not copied source code.

## Upstream materials reviewed

### Hummingbot
- Repository: https://github.com/hummingbot/hummingbot
- Licence: https://github.com/hummingbot/hummingbot/blob/master/LICENSE
- Strategy/controller example: https://github.com/hummingbot/hummingbot/blob/master/controllers/directional_trading/bollinger_v2.py
- Order lifecycle example: https://github.com/hummingbot/hummingbot/blob/master/controllers/generic/examples/full_trading_example.py
- Position executor: https://github.com/hummingbot/hummingbot/blob/master/hummingbot/strategy_v2/executors/position_executor/position_executor.py
- Official docs: https://hummingbot.org/docs/

Relevant patterns:
1. Separate signal/controller logic from exchange connector and order execution.
2. Represent positions and orders as explicit lifecycle objects rather than loosely coupled global variables.
3. Configure stop-loss, take-profit and time limits as explicit position risk controls.
4. Keep exchange-specific details behind a connector interface.
5. Treat strategy controllers as signal producers; execution components own order state and fills.

### Freqtrade
- Repository: https://github.com/freqtrade/freqtrade
- Licence metadata: GPL-3.0
- Strategy interface: https://github.com/freqtrade/freqtrade/blob/develop/freqtrade/strategy/interface.py
- Backtesting engine: https://github.com/freqtrade/freqtrade/blob/develop/freqtrade/optimize/backtesting.py
- Strategy guide: https://www.freqtrade.io/en/stable/strategy-101/
- Backtesting guide: https://www.freqtrade.io/en/stable/backtesting/
- Dry-run configuration: https://www.freqtrade.io/en/stable/configuration/

Relevant patterns:
1. Separate strategy signals from the runtime and exchange adapter.
2. Compare historical backtests with forward/dry-run results.
3. Include trading fees and realistic fill assumptions.
4. Run lookahead and recursive-indicator analysis to detect common backtest flaws.
5. Preserve reproducible configuration, downloaded candle data, and exported trade-level results.

## TradeNuro current baseline

Reviewed branch head: `4fe798e9764ae14e6b758885870ce030270f375a`.

Current implementation already has:
- Multi-timeframe 1h / 15m / 5m closed-candle strategy in `tradenuro/day_strategy.py`.
- Paper service using public market-data endpoints only in `tradenuro/day_paper_service.py`.
- Risk calculations in `tradenuro/risk.py`.
- Historical simulator with fees, adverse slippage, next-candle-open execution, and conservative stop-first handling in `tradenuro/day_backtest.py` and `tradenuro/backtest.py`.
- Pakistan-time session rules and a 30-entry daily maximum in `tradenuro/session_rules.py`.
- Existing unit tests in `tests/`.

The current research report in `tradenuro/README.md` is negative: the latest 90-day run lost 4.904% (68 trades, profit factor 0.388); the chronological holdout lost 1.73% (11 trades, profit factor 0.097). This is a **no-live-trading result**. Passing unit tests proves code behavior, not a profitable edge.

The old root `main.py` is a legacy prototype and is not the architecture to extend. The modular `tradenuro/` package is the research baseline. Avoid treating the old script as a second live-capable engine.

## Implemented paper lifecycle component (2026-12-30)\n\nAdded `tradenuro/paper_execution.py` as an independently implemented, paper-only order/position lifecycle module, drawing architectural inspiration from Hummingbot without copying its source. It tracks pending/partial/filled/cancelled/rejected orders, weighted-average partial fills, fee allocation, partial exits, realized net PnL, duplicate fill-event idempotency, a time-exit predicate, and conservative stop-first barrier collisions. Tests are in `tests/test_paper_execution.py`. This component is currently isolated and is **not yet wired into `day_paper_service.py`**; integration is a separate step after interface and restart-persistence review.\n\n## Integration decisions

| Area | Reference | TradeNuro action |
|---|---|---|
| Signal interface | Hummingbot controller / Freqtrade strategy separation | Keep `evaluate_day_setup()` pure; standardize a typed signal result and reason codes. |
| Market data | Hummingbot connectors | Keep public candle feed isolated; add a provider interface and candle integrity checks. |
| Order/position lifecycle | Hummingbot position executor | Implement and test a paper position state machine before any exchange order adapter. |
| Risk controls | Hummingbot triple barriers + existing TradeNuro risk module | Retain hard risk gate, daily lock, max notional, kill switch; add time barrier and explicit fill/fee model. |
| Research | Freqtrade backtesting / analysis workflow | Use Freqtrade as a separate GPL-licensed benchmark; do not embed GPL source in TradeNuro. |
| Validation | Freqtrade lookahead/recursive checks | Add equivalent independent tests for lookahead, indicator warm-up, candle gaps, and next-bar execution. |

## Next implementation sequence

1. Keep all work on `foundation/testnet-first`; no production branch merge.
2. Add deterministic signal/result schemas and a paper position lifecycle state machine.
3. Add unit tests for partial fills, rejected orders, duplicate events, stop/target collisions, time exits, fees, and restart recovery.
4. Build a separate Freqtrade dry-run/backtest configuration for BTC/USDT with no live API credentials; compare trade timestamps and costs, not just headline profit.
5. Run chronological walk-forward tests across bull, bear, and sideways regimes; reserve a final untouched holdout.
6. Record all results, including zero-trade periods, drawdown, profit factor, expectancy, fees, slippage, and trade count.
7. Do not enable live mode unless the strategy demonstrates positive net expectancy out-of-sample and the paper service matches the simulator closely over an extended forward test.

## Safety boundary

This research work does not authorize real-money trading. No exchange keys, live order methods, or live deployment are to be added as part of this audit. A target of 20–30 trades/day is not a quota: valid setups and risk controls take priority. The current one-hour session with five-minute decisions cannot produce 20–30 completed entries; changing the session or timeframe requires separate validation.
