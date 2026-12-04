# GitHub Actions paper-scan mode

This is a **scheduled paper scanner**, not a 24/7 server. It runs one scan using public Kraken Spot market data (BTC/USDT proxy for the BTCUSDT paper strategy) and simulated execution only. No Binance API keys or exchange order permissions are used.

## Start

1. Open the repository's Actions tab.
2. Select **TradeNuro scheduled paper scans**.
3. Choose **Run workflow** and select `foundation/testnet-first`.
4. Open the run and inspect the `Run one live-data paper scan` step and uploaded artifact.

A push to `foundation/testnet-first` that changes `tradenuro/**`, `tests/**`, or this workflow also starts a scan.

## Schedule limitation

GitHub scheduled workflows run from the repository's **default branch**, not an arbitrary feature branch. The five-minute cron in this file will become active only after this workflow is merged into the default branch. It is not a guaranteed exact five-minute execution interval: GitHub can delay scheduled jobs, and usage limits apply.

## State and safety

- The workflow restores the latest matching GitHub Actions cache, runs one scan, then saves the updated state under a unique run key.
- Each run also uploads a 30-day artifact containing the state and health JSON for inspection/recovery.
- GitHub cache is best-effort storage and can be evicted. It is not a transactional database; inspect artifacts and do not treat this as production-grade account ledger persistence.
- If state cannot be restored, the service may initialize a fresh simulated account. Never interpret that as real funds or continuous verified PnL.
- The scanner processes closed candles and ignores duplicate candle timestamps.
- Strategy sizing is 0.5% risk budget, 25% maximum notional, and a 2% daily loss lock.
- GitHub-hosted scans use Kraken public OHLC/ticker endpoints because Binance returned HTTP 451 from the hosted runner network. The strategy remains a BTC/USDT Spot paper model; the Kraken feed is a market-data proxy, not Binance execution data.\n- All orders are simulated. The workflow has no live order code and requires no Binance credentials.
- Scheduled runs are intermittent. They do not manage open paper positions continuously between runs; stops/targets are checked when the next scan executes.
- Do not add secrets or API keys to repository variables or workflow files.
