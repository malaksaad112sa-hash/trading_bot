# GitHub Actions paper-scan mode

This is a periodic **paper-only scanner**, not a 24/7 process. It reads Kraken public BTC/USDT market data as a proxy for the BTCUSDT paper strategy and simulates fills only. It has no exchange credentials and cannot submit orders.

## Run a manual scan

1. Open the repository's Actions tab.
2. Select **TradeNuro scheduled paper scans**.
3. Choose **Run workflow** on the reviewed code branch.
4. Inspect the run output and uploaded diagnostic artifact.

## Schedule limitation

GitHub scheduled workflows execute only from the repository's default branch. A schedule defined on a feature branch does not run until the workflow is reviewed and merged into the default branch. GitHub may delay scheduled jobs; a five-minute cron is not an exact execution guarantee.

## Durable state

- The workflow checks out the dedicated `tradenuro-paper-state` branch before scanning.
- It validates the existing BTCUSDT state file, copies it into the working directory, runs tests and one paper scan, then commits the updated state and health files back to the state branch.
- Missing or invalid state causes the job to fail; it must never silently create a fresh paper account.
- The workflow declares `permissions: contents: write`; repository Actions settings must allow the workflow token to write contents.
- A 30-day artifact is also uploaded for diagnostics, but the state branch is the continuity store.
- Do not manually reset or delete the state file while a paper position is open. Add `tradenuro-paper-data/KILL_SWITCH` on the state branch to block new entries.

## Market data and execution

- GitHub-hosted runners previously received HTTP 451 from Binance public endpoints, so the scanner uses Kraken public XBT/USDT OHLC and ticker data as a proxy.
- Kraken data is not Binance execution data. No Binance authenticated endpoint, API key, or order method is used.
- GitHub Actions is an intermittent scanner. It cannot continuously manage a position between scheduled scans; stop/target checks occur only when a scan runs.
- Paper assumptions: 100 USDT virtual cash, 0.5% risk budget, 25% maximum notional, 2% daily loss lock, 0.10% fee and 0.05% adverse slippage per side.
- The one-hour entry session is 21:00–22:00 PKT. This is a research setting, not a proven optimal trading window.
- Daily attempt rule: one entry initially; a second entry only if the first trade closes at a net loss; maximum two entries per PKT day.

## Live-trading status

Live order execution is not implemented in this paper service. Do not add trading keys or change this workflow to live mode. Passing tests proves code paths covered by tests, not profitability or production readiness.
