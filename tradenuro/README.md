# TradeNuro AI — paper-only research

**Live execution is not implemented. This package cannot submit exchange orders.**

## Current evidence

The latest 90-day day-strategy report using the configured 21:00–22:00 PKT session and the daily attempt rule recorded one completed trade, -0.113% net return, and zero trades in the chronological holdout. That sample is far too small to establish an edge. Earlier strategy tests were also negative after fees and slippage (90-day 15m: -3.67%; 365-day 1h: -3.944%). Do not advance this strategy to real-money execution.

## Paper configuration

- BTCUSDT Spot, long-only; no leverage.
- Kraken public BTC/USDT (XBT/USDT) market data is used by the hosted paper scanner as a proxy because Binance public endpoints returned HTTP 451 on the GitHub runner.
- Entry window: 21:00–22:00 Pakistan Standard Time. Entries require the completed 5m candle's close time to be inside the window.
- Virtual cash: 100 USDT.
- Risk budget: 0.5% equity per trade; 25% maximum notional; 2% daily equity-loss lock.
- Simulated costs: 0.10% fee and 0.05% adverse slippage per side.
- Daily attempt policy: first entry allowed; second only after the first trade closes at a strictly negative net P&L; no more than two entries per PKT day. A win or breakeven stops entries for the day.
- Open positions remain managed outside the entry window and are liquidated at PKT midnight.

## Components

- `day_strategy.py`: 1h trend regime, 15m breakout/EMA20 pullback, 5m confirmation; unfinished or malformed candles are rejected.
- `day_paper_service.py`: simulated execution, state validation, kill switch, stale-feed rejection, daily counters, and atomic persistence.
- `day_backtest.py`: historical simulator with the same PKT session, daily attempt policy, and stop/target-first exit ordering.
- `session_rules.py`: PKT date, session, and daily entry rules.

## Run tests

```bash
python -m unittest discover -s tests -v
```

## Run a single paper scan

```bash
TRADENURO_DATA_PROVIDER=kraken \
TRADENURO_SESSION_START_PK=21:00 \
python -c "from tradenuro.day_paper_service import run_once; run_once()"
```

For continuous local paper polling, use `docker compose -f docker-compose.paper.yml up -d --build`. GitHub Actions is a periodic scanner, not a continuously running trading host.

## Historical research

```bash
TRADENURO_SESSION_START_PK=21:00 \
python -m tradenuro.day_backtest --symbol BTCUSDT --days 90 --cash 100
```

Use a chronological holdout and realistic costs. A successful workflow or unit-test suite validates code behavior only; it does not prove profitability.

## Safety

- No exchange API keys, authenticated order endpoints, or live order executor are included.
- The legacy root `main.py` is an old in-memory paper demo; it is not this service and is not live trading software.
- Do not merge or enable live mode on the basis of the current results.
