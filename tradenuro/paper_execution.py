"""Deterministic paper order/position lifecycle.

Inspired by Hummingbot's separation of order tracking from position management.
This module is independently implemented for TradeNuro; it has no exchange adapter
and cannot submit real orders.
"""
from dataclasses import dataclass, field
import math


@dataclass
class PaperOrder:
    order_id: str
    side: str
    quantity: float
    status: str = "PENDING"
    filled_quantity: float = 0.0
    average_fill_price: float = 0.0
    fees_paid: float = 0.0
    stop_price: float | None = None
    target_price: float | None = None
    opened_at_ms: int = 0

    @property
    def remaining_quantity(self):
        return max(0.0, self.quantity - self.filled_quantity)


@dataclass
class PaperPosition:
    quantity: float
    entry_notional: float
    entry_fees_remaining: float
    opened_at_ms: int
    stop_price: float
    target_price: float

    @property
    def average_entry_price(self):
        return self.entry_notional / self.quantity if self.quantity else 0.0


@dataclass
class PaperExecution:
    """Small paper ledger with idempotent fill events and partial-fill accounting."""
    fee_rate: float = 0.001
    orders: dict = field(default_factory=dict)
    position: PaperPosition | None = None
    realized_pnl: float = 0.0
    processed_event_ids: set = field(default_factory=set)

    def __post_init__(self):
        if not math.isfinite(self.fee_rate) or not 0 <= self.fee_rate < 1:
            raise ValueError("fee_rate must be finite and in [0, 1)")

    def _new_order(self, order_id, side, quantity):
        if not isinstance(order_id, str) or not order_id.strip():
            raise ValueError("order_id must be a non-empty string")
        if order_id in self.orders:
            raise ValueError("order_id already exists")
        if not math.isfinite(quantity) or quantity <= 0:
            raise ValueError("quantity must be finite and positive")
        order = PaperOrder(order_id=order_id, side=side, quantity=float(quantity))
        self.orders[order_id] = order
        return order

    def submit_entry(self, order_id, quantity, stop_price, target_price, opened_at_ms=0):
        if self.position is not None:
            raise ValueError("cannot submit entry while a position is open")
        if any(o.side == "ENTRY" and o.status in {"PENDING", "PARTIAL"}
               for o in self.orders.values()):
            raise ValueError("an entry order is already active")
        if not all(math.isfinite(x) and x > 0 for x in (stop_price, target_price)):
            raise ValueError("stop and target must be finite and positive")
        if stop_price >= target_price:
            raise ValueError("stop must be below target for long-only Spot")
        if not isinstance(opened_at_ms, int) or opened_at_ms < 0:
            raise ValueError("opened_at_ms must be a non-negative integer")
        order = self._new_order(order_id, "ENTRY", quantity)
        order.stop_price = float(stop_price)
        order.target_price = float(target_price)
        order.opened_at_ms = opened_at_ms
        return order

    def submit_exit(self, order_id, quantity=None):
        if self.position is None or self.position.quantity <= 0:
            raise ValueError("cannot submit exit without an open position")
        if any(o.side == "EXIT" and o.status in {"PENDING", "PARTIAL"}
               for o in self.orders.values()):
            raise ValueError("an exit order is already active")
        amount = self.position.quantity if quantity is None else float(quantity)
        if not math.isfinite(amount) or amount <= 0 or amount > self.position.quantity + 1e-12:
            raise ValueError("exit quantity exceeds open position")
        return self._new_order(order_id, "EXIT", amount)

    def apply_fill(self, order_id, event_id, quantity, price):
        """Apply one unique fill event. Duplicate event IDs are harmless no-ops."""
        if not isinstance(event_id, str) or not event_id.strip():
            raise ValueError("event_id must be a non-empty string")
        if event_id in self.processed_event_ids:
            return {"event": "DUPLICATE_FILL_IGNORED"}
        order = self.orders.get(order_id)
        if order is None:
            raise ValueError("unknown order_id")
        if order.status not in {"PENDING", "PARTIAL"}:
            raise ValueError("order is not fillable")
        if not math.isfinite(quantity) or quantity <= 0:
            raise ValueError("fill quantity must be finite and positive")
        if not math.isfinite(price) or price <= 0:
            raise ValueError("fill price must be finite and positive")
        if quantity > order.remaining_quantity + 1e-12:
            raise ValueError("fill exceeds order remaining quantity")

        fee = quantity * price * self.fee_rate
        if order.side == "ENTRY":
            if self.position is None:
                self.position = PaperPosition(
                    quantity=0.0, entry_notional=0.0, entry_fees_remaining=0.0,
                    opened_at_ms=0, stop_price=0.0, target_price=0.0)
            if not order.stop_price < price < order.target_price:
                raise ValueError("entry fill must be between stop and target")
            if self.position.quantity == 0:
                self.position.stop_price = order.stop_price
                self.position.target_price = order.target_price
                self.position.opened_at_ms = order.opened_at_ms
            self.position.quantity += quantity
            self.position.entry_notional += quantity * price
            self.position.entry_fees_remaining += fee
        else:
            if self.position is None or quantity > self.position.quantity + 1e-12:
                raise ValueError("exit fill exceeds open position")
            fraction = quantity / self.position.quantity
            allocated_notional = self.position.entry_notional * fraction
            allocated_entry_fee = self.position.entry_fees_remaining * fraction
            exit_proceeds = quantity * price - fee
            self.realized_pnl += exit_proceeds - allocated_notional - allocated_entry_fee
            self.position.quantity -= quantity
            self.position.entry_notional -= allocated_notional
            self.position.entry_fees_remaining -= allocated_entry_fee
            if self.position.quantity <= 1e-12:
                self.position = None

        order.filled_quantity += quantity
        order.average_fill_price = (
            (order.average_fill_price * (order.filled_quantity - quantity) + price * quantity)
            / order.filled_quantity
        )
        order.fees_paid += fee
        order.status = "FILLED" if order.remaining_quantity <= 1e-12 else "PARTIAL"
        self.processed_event_ids.add(event_id)
        return {"event": "FILL_APPLIED", "order_status": order.status,
                "filled_quantity": order.filled_quantity, "fee": fee}

    def cancel_order(self, order_id):
        order = self.orders.get(order_id)
        if order is None:
            raise ValueError("unknown order_id")
        if order.status in {"FILLED", "CANCELLED", "REJECTED"}:
            return {"event": "TERMINAL_ORDER_UNCHANGED", "status": order.status}
        order.status = "CANCELLED"
        return {"event": "ORDER_CANCELLED", "status": order.status}

    def reject_order(self, order_id, reason="rejected"):
        order = self.orders.get(order_id)
        if order is None:
            raise ValueError("unknown order_id")
        if order.status in {"FILLED", "CANCELLED", "REJECTED"}:
            return {"event": "TERMINAL_ORDER_UNCHANGED", "status": order.status}
        order.status = "REJECTED"
        return {"event": "ORDER_REJECTED", "reason": str(reason)[:160]}

    def time_exit_due(self, now_ms, max_holding_ms):
        if self.position is None:
            return False
        if not isinstance(now_ms, int) or not isinstance(max_holding_ms, int):
            raise ValueError("time values must be integers")
        if now_ms < 0 or max_holding_ms <= 0:
            raise ValueError("invalid time barrier")
        return now_ms - self.position.opened_at_ms >= max_holding_ms

    @staticmethod
    def protective_exit_reason(low, high, stop_price, target_price):
        values = (low, high, stop_price, target_price)
        if any(not math.isfinite(x) or x <= 0 for x in values) or low > high:
            raise ValueError("invalid candle or protective levels")
        stop_hit, target_hit = low <= stop_price, high >= target_price
        if stop_hit:
            return "stop_loss"  # conservative when both barriers hit in one candle
        if target_hit:
            return "take_profit"
        return None
