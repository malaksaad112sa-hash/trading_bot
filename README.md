# TradeNuro AI

**Status: PAPER ONLY — live trading is not implemented or enabled.**

TradeNuro is a BTCUSDT Spot research and paper-trading system. It uses closed-candle signals, simulated fills, persisted account state, and explicit risk controls. It does not place Binance or Kraken orders.

## Current configuration

- Market: BTCUSDT Spot, long-only; no leverage.
- Data: Kraken public BTC/USDT (XBT/USDT) feed as a market-data proxy because GitHub-hosted runners previously returned HTTP 451 for Binance public endpoints.
- Entry session: 21:00–22:00 Pakistan Standard Time (PKT).
- Paper capital: 100 USDT.
- Risk budget: 0.5% of equity per trade.
- Maximum notional exposure: 25% of available cash.
- Daily loss lock: 2% of start-of-PKT-day equity.
- Simulated costs: 0.10% fee and 0.05% adverse slippage per side.
- Daily entry cap: up to 30 valid entries per PKT day; no forced trades. The one-hour session and 5-minute decision cadence currently limit the theoretical maximum to 12 entry decisions.

The session time is a research setting, not a proven profitable time.

## Components

- `tradenuro/day_strategy.py`: 1h trend filter, 15m breakout/pullback setup, and 5m confirmation.
- `tradenuro/day_paper_service.py`: closed-candle paper execution, stop/target handling, daily lock, kill switch, and persisted account state.
- `tradenuro/day_backtest.py`: historical simulation using the same PKT session and 30-entry daily cap.
- `tradenuro/session_rules.py`: PKT session and daily entry policy.
- `.github/workflows/`: automated tests, research runs, and periodic paper scans.
- `tradenuro-paper-state` branch: durable paper-account JSON and health report for GitHub Actions.

## Run tests

```bash
python -m unittest discover -s tests -v
```

## Run one local paper scan

```bash
TRADENURO_DATA_PROVIDER=kraken \
TRADENURO_SESSION_START_PK=21:00 \
TRADENURO_DAY_STATE_PATH=tradenuro-paper-data/day_paper_state.json \
TRADENURO_HEALTH_PATH=tradenuro-paper-data/health.json \
TRADENURO_KILL_SWITCH_PATH=tradenuro-paper-data/KILL_SWITCH \
python -c "from tradenuro.day_paper_service import run_once; run_once()"
```

For continuous local paper polling, use the documented Docker Compose setup in [deploy/PAPER_SERVICE.md](deploy/PAPER_SERVICE.md). GitHub Actions is a periodic scanner, not a 24/7 service.

## Historical research

```bash
TRADENURO_SESSION_START_PK=21:00 \
python -m tradenuro.day_backtest --symbol BTCUSDT --days 90 --cash 100
```

Backtests are estimates, not guarantees. Review net return after costs, drawdown, sample size, and chronological holdout results. Do not approve a strategy based only on a successful test run.

## Legacy script warning

The root `main.py` is an older in-memory paper-trading demo. It is not TradeNuro's validated service, has no durable account ledger, and must not be treated as a live trading bot. Use the `tradenuro/` package and its paper-only workflows instead.

## Live-trading status

There is no authenticated exchange execution module in TradeNuro. Do not add API keys or enable real-money orders. Live trading requires a separate implementation, independent code review, exchange testnet validation, operational monitoring, and sustained positive out-of-sample paper results. Passing unit tests alone does not establish profitability or readiness.
