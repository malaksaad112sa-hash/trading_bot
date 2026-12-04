"""Fail-closed configuration for TradeNuro AI."""
from dataclasses import dataclass

@dataclass(frozen=True)
class Settings:
    symbol: str = "BTCUSDT"
    interval: str = "15m"
    starting_cash_usdt: float = 100.0
    risk_per_trade: float = 0.005
    max_daily_loss: float = 0.02
    max_position_fraction: float = 0.25
    stop_loss_fraction: float = 0.015
    reward_risk: float = 2.0
    paper_mode: bool = True
    live_trading_enabled: bool = False

    def validate(self):
        if not self.paper_mode or self.live_trading_enabled:
            raise ValueError("Live execution is not implemented; paper mode is mandatory.")
        if self.starting_cash_usdt <= 0:
            raise ValueError("Starting cash must be positive.")
        if not 0 < self.risk_per_trade <= 0.005:
            raise ValueError("Risk per trade must be in (0, 0.5%].")
        if not 0 < self.max_daily_loss <= 0.02:
            raise ValueError("Daily loss limit must be in (0, 2%].")
        if not 0 < self.max_position_fraction <= 0.25:
            raise ValueError("Position cap must be in (0, 25%].")
        if not 0 < self.stop_loss_fraction < 1 or self.reward_risk <= 0:
            raise ValueError("Invalid stop-loss or reward/risk setting.")

SETTINGS = Settings()
SETTINGS.validate()
