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
            if not order.stop_price < price < order.target_price:
                raise ValueError("entry fill must be between stop and target")
            if self.position is None:
                self.position = PaperPosition(
                    quantity=0.0, entry_notional=0.0, entry_fees_remaining=0.0,
                    opened_at_ms=0, stop_price=0.0, target_price=0.0)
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


    def to_state(self):
        """Return a JSON-compatible snapshot for durable paper-only recovery."""
        return {
            "schema_version": 1,
            "fee_rate": self.fee_rate,
            "orders": {
                order_id: {
                    "order_id": order.order_id,
                    "side": order.side,
                    "quantity": order.quantity,
                    "status": order.status,
                    "filled_quantity": order.filled_quantity,
                    "average_fill_price": order.average_fill_price,
                    "fees_paid": order.fees_paid,
                    "stop_price": order.stop_price,
                    "target_price": order.target_price,
                    "opened_at_ms": order.opened_at_ms,
                }
                for order_id, order in self.orders.items()
            },
            "position": None if self.position is None else {
                "quantity": self.position.quantity,
                "entry_notional": self.position.entry_notional,
                "entry_fees_remaining": self.position.entry_fees_remaining,
                "opened_at_ms": self.position.opened_at_ms,
                "stop_price": self.position.stop_price,
                "target_price": self.position.target_price,
            },
            "realized_pnl": self.realized_pnl,
            "processed_event_ids": sorted(self.processed_event_ids),
        }

    @classmethod
    def from_state(cls, state):
        """Restore a snapshot only after validating its schema and invariants."""
        if not isinstance(state, dict) or state.get("schema_version") != 1:
            raise ValueError("unsupported or invalid paper execution state")
        required = {"fee_rate", "orders", "position", "realized_pnl", "processed_event_ids"}
        if not required.issubset(state):
            raise ValueError("paper execution state is incomplete")
        engine = cls(fee_rate=float(state["fee_rate"]))
        realized = float(state["realized_pnl"])
        if not math.isfinite(realized):
            raise ValueError("realized_pnl must be finite")
        raw_orders = state["orders"]
        if not isinstance(raw_orders, dict):
            raise ValueError("orders must be a mapping")
        for order_id, raw in raw_orders.items():
            if not isinstance(raw, dict) or raw.get("order_id") != order_id:
                raise ValueError("order identity is invalid")
            try:
                order = PaperOrder(
                    order_id=order_id,
                    side=raw["side"],
                    quantity=float(raw["quantity"]),
                    status=raw["status"],
                    filled_quantity=float(raw["filled_quantity"]),
                    average_fill_price=float(raw["average_fill_price"]),
                    fees_paid=float(raw["fees_paid"]),
                    stop_price=None if raw.get("stop_price") is None else float(raw["stop_price"]),
                    target_price=None if raw.get("target_price") is None else float(raw["target_price"]),
                    opened_at_ms=raw["opened_at_ms"],
                )
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError("order state is incomplete or invalid") from exc
            numbers = (order.quantity, order.filled_quantity, order.average_fill_price, order.fees_paid)
            if (order.side not in {"ENTRY", "EXIT"}
                    or order.status not in {"PENDING", "PARTIAL", "FILLED", "CANCELLED", "REJECTED"}
                    or not all(math.isfinite(x) for x in numbers)
                    or order.quantity <= 0 or order.filled_quantity < 0
                    or order.filled_quantity > order.quantity + 1e-12
                    or order.average_fill_price < 0 or order.fees_paid < 0
                    or not isinstance(order.opened_at_ms, int) or order.opened_at_ms < 0):
                raise ValueError("order state violates numeric or status invariants")
            remaining = order.quantity - order.filled_quantity
            if order.status == "FILLED" and remaining > 1e-12:
                raise ValueError("filled order has remaining quantity")
            if order.status == "PENDING" and order.filled_quantity > 1e-12:
                raise ValueError("pending order contains fills")
            if order.status == "PARTIAL" and not (order.filled_quantity > 0 and remaining > 1e-12):
                raise ValueError("partial order quantities are inconsistent")
            if order.filled_quantity > 0 and order.average_fill_price <= 0:
                raise ValueError("filled order has no average fill price")
            if order.side == "ENTRY":
                if (order.stop_price is None or order.target_price is None
                        or not math.isfinite(order.stop_price) or not math.isfinite(order.target_price)
                        or order.stop_price <= 0 or order.stop_price >= order.target_price):
                    raise ValueError("entry protective levels are invalid")
            elif order.stop_price is not None or order.target_price is not None:
                raise ValueError("exit order must not define entry protective levels")
            engine.orders[order_id] = order

        raw_position = state["position"]
        if raw_position is not None:
            if not isinstance(raw_position, dict):
                raise ValueError("position must be a mapping or null")
            try:
                position = PaperPosition(
                    quantity=float(raw_position["quantity"]),
                    entry_notional=float(raw_position["entry_notional"]),
                    entry_fees_remaining=float(raw_position["entry_fees_remaining"]),
                    opened_at_ms=raw_position["opened_at_ms"],
                    stop_price=float(raw_position["stop_price"]),
                    target_price=float(raw_position["target_price"]),
                )
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError("position state is incomplete or invalid") from exc
            values = (position.quantity, position.entry_notional, position.entry_fees_remaining,
                      position.stop_price, position.target_price)
            if (not all(math.isfinite(x) for x in values)
                    or position.quantity <= 0 or position.entry_notional <= 0
                    or position.entry_fees_remaining < 0
                    or not isinstance(position.opened_at_ms, int) or position.opened_at_ms < 0
                    or position.stop_price <= 0 or position.stop_price >= position.target_price):
                raise ValueError("position state violates invariants")
            engine.position = position

        event_ids = state["processed_event_ids"]
        if (not isinstance(event_ids, list)
                or any(not isinstance(x, str) or not x.strip() for x in event_ids)
                or len(set(event_ids)) != len(event_ids)):
            raise ValueError("processed event IDs are invalid")
        engine.processed_event_ids = set(event_ids)
        engine.realized_pnl = realized
        if engine.position is None and any(
                order.side == "EXIT" and order.status in {"PENDING", "PARTIAL"}
                for order in engine.orders.values()):
            raise ValueError("active exit order has no open position")
        return engine
