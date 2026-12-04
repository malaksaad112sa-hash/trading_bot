"""Pure risk calculations; no exchange connectivity or order placement."""
from dataclasses import dataclass

@dataclass(frozen=True)
class TradePlan:
    quantity: float
    entry: float
    stop: float
    target: float
    risk_usdt: float

def make_plan(cash: float, entry: float, risk_fraction: float = 0.005,
              stop_fraction: float = 0.015, reward_risk: float = 2.0,
              max_position_fraction: float = 0.25) -> TradePlan:
    values = (cash, entry, risk_fraction, stop_fraction, reward_risk, max_position_fraction)
    if any(v <= 0 for v in values) or stop_fraction >= 1:
        raise ValueError("All inputs must be positive and stop_fraction below 1.")
    risk_budget = cash * risk_fraction
    stop = entry * (1 - stop_fraction)
    quantity_by_risk = risk_budget / (entry - stop)
    quantity_by_cap = (cash * max_position_fraction) / entry
    quantity = min(quantity_by_risk, quantity_by_cap)
    return TradePlan(quantity, entry, stop, entry + (entry-stop)*reward_risk,
                     (entry-stop)*quantity)

def daily_loss_locked(start_equity: float, current_equity: float,
                      max_loss_fraction: float = 0.02) -> bool:
    if start_equity <= 0 or current_equity < 0 or not 0 < max_loss_fraction <= 0.02:
        raise ValueError("Invalid equity or daily loss limit.")
    return current_equity <= start_equity * (1 - max_loss_fraction)
