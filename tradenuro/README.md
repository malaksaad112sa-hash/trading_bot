# TradeNuro AI — safe foundation

This package is an isolated first milestone on `foundation/testnet-first`.
It fetches public Binance market candles and emits a signal only.

## Safety boundary
- No API keys, authenticated endpoints, order methods, or live execution code.
- Paper/signal-only mode is mandatory; configuration rejects live mode.
- Risk defaults: 0.5% maximum risk per trade, 2% daily loss lock, 25% notional cap.
- Strategy uses closed candles only.

## Run
From the repository root: `python -m tradenuro.app`
Run tests: `python -m unittest discover -s tests -v`

This is not a profitable-strategy claim and is not ready to trade real funds.
Next gates: robust historical backtesting with fees/slippage, persistent paper ledger,
exchange symbol-filter validation, restart/reconciliation tests, and extended paper
forward-testing. Live execution remains out of scope until all gates pass.
