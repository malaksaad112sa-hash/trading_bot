# TradeNuro continuous paper service

This process polls **Kraken public BTC/USDT market data** (Kraken pair alias XBTUSDT) for 1h/15m/5m candles and simulates BTCUSDT paper trades. The GitHub-hosted runner received HTTP 451 from Binance's public API, so Kraken is used as a market-data proxy for the same BTC/USDT instrument. This does not execute trades on either exchange and requires no API credentials.

## Run with Docker Compose

The compose configuration defaults to Kraken public BTC/USDT data and a one-hour entry window of **21:00–22:00 Pakistan Standard Time (PKT)**. This is an initial research window, not a proven profitable time; evaluate it against other windows using paper results.

From the repository root on an always-on Linux host with Docker Compose installed:

```bash
docker compose -f docker-compose.paper.yml up -d --build
docker compose -f docker-compose.paper.yml logs -f
```

Persistent state and health files are stored in the named volume `tradenuro-paper-data`. The container restarts after process or host restarts. This repository change does not deploy or start a remote server by itself.

## Controls

- Stop service: `docker compose -f docker-compose.paper.yml down`
- Pause new entries: create the file `KILL_SWITCH` in the mounted `/data` volume; existing paper positions continue to be managed for exits.
- Resume new entries: remove `KILL_SWITCH`.
- Inspect heartbeat: `/data/health.json`
- Inspect account state: `/data/day_paper_state.json`
- Change the one-hour PKT window by setting `TRADENURO_SESSION_START_PK=HH:MM` (24-hour time) in the service environment. If unset or invalid, new entries remain disabled; open paper positions are still managed.

For a one-off local run: `python -m tradenuro.day_paper_service`.

## Paper assumptions

- Starting simulated cash: 100 USDT.
- 0.5% equity risk budget per trade; stop at 2x 15m ATR; 2R target.
- 25% maximum notional exposure; 2% daily equity-loss lock.
- Estimated 0.10% fee and 0.05% adverse slippage per side.
- Signals use closed candles. Since this is a live poller rather than a historical exchange fill simulator, paper entries use the current public ticker price after a newly closed 5m signal is observed. Actual latency and fills may differ.
- Intrabar stop and target collisions resolve stop-first. Positions are closed at Pakistan midnight (PKT).

## Safety and limitations

This service is PAPER_ONLY. Kraken data is a BTC/USDT market-data proxy; it does not connect to Binance authenticated endpoints. No live order execution exists in this module. The kill switch blocks new entries; it does not intentionally abandon open paper positions. A persistent host is required for continuous operation. GitHub Actions is not a 24/7 runtime. Never store Binance trading keys in this service.


## GitHub Actions paper scanner

The scheduled scanner uses the dedicated `tradenuro-paper-state` branch as its durable account store. The JSON account file, latest health report, and optional `KILL_SWITCH` file are restored before each scan and committed back only after a successful scan. The workflow validates the state schema and BTCUSDT symbol before running; if the state branch or state file cannot be read, the job fails rather than creating a fresh account. The scanner also keeps a 30-day run artifact for diagnostics.

Required repository setting: the workflow's `GITHUB_TOKEN` must be allowed to write repository contents. The workflow declares `permissions: contents: write`. Do not delete or manually reset the state file while a paper position is open. To pause new entries, add `tradenuro-paper-data/KILL_SWITCH` to the `tradenuro-paper-state` branch; remove it to resume. The state branch is separate from code and is not a substitute for an independently backed-up trading ledger.

Important GitHub limitation: scheduled workflows execute only from the repository's default branch. The feature-branch workflow can be validated with push runs, but recurring scheduled scans will not start until the reviewed code is merged into the default branch. Do not merge until the PR is reviewed. GitHub Actions is a periodic scanner, not a continuously running 24/7 process.
