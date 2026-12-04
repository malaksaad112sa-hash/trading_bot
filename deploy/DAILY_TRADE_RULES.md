# TradeNuro daily trade rules

TradeNuro remains paper-only. The daily entry policy is:

1. A first trade that closes with positive net P&L ends trading for that day.
2. A first trade that closes with zero or negative net P&L permits one final entry.
3. After the second entry closes, no further entries are permitted that day, regardless of outcome.
4. The existing 2% daily equity-loss lock and kill switch override this policy.
5. The entry counter and outcome flags are persisted in the paper-state file. Existing version-1 state files receive additive defaults when loaded.

This policy limits entries; it does not guarantee that the second trade will recover a first loss. Live order execution remains disabled.

The one-hour daily session start time is intentionally not hard-coded yet; it must be configured explicitly before session-window enforcement is enabled.
