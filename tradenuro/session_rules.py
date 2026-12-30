"""Pakistan-time session and daily attempt rules for paper trading."""
import os
from datetime import datetime, timedelta, timezone

PKT = timezone(timedelta(hours=5))
MAX_DAILY_ENTRIES = 30


def pakistan_day(timestamp_ms):
    return datetime.fromtimestamp(timestamp_ms / 1000, PKT).date().isoformat()


def entry_allowed(day_entry_count, first_trade_net_pnl=None):
    """Allow up to 30 valid entries per PKT day; never force a trade."""
    try:
        count = int(day_entry_count)
    except (TypeError, ValueError):
        return False
    return 0 <= count < MAX_DAILY_ENTRIES


def session_window_open(now=None, start_override=None):
    """One-hour PKT window. Missing/invalid configuration fails closed."""
    start = (start_override if start_override is not None else os.getenv("TRADENURO_SESSION_START_PK", "")).strip()
    try:
        hour_text, minute_text = start.split(":", 1)
        hour, minute = int(hour_text), int(minute_text)
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            return False
    except (ValueError, TypeError):
        return False
    current = now.astimezone(PKT) if now is not None else datetime.now(PKT)
    start_minute = hour * 60 + minute
    current_minute = current.hour * 60 + current.minute
    return 0 <= (current_minute - start_minute) % 1440 < 60
