import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from tradenuro.day_paper_service import (
    default_state, _close_position, process_closed_candle
)


def candle_rows():
    hourly = [[i * 3_600_000, 100, 101, 99, 100, 1000] for i in range(70)]
    fifteen = [[i * 900_000, 100, 101, 99, 100, 1000] for i in range(120)]
    five = [[i * 300_000, 100, 101, 99, 100, 1000] for i in range(100)]
    return hourly, fifteen, five


class DailyTradeRuleTests(unittest.TestCase):
    def position(self, entry_cost=10.01):
        return {"qty": 0.1, "entry_fill": 100.0, "entry_cost": entry_cost,
                "stop": 90.0, "target": 110.0, "opened_at": 0, "setup": "test"}

    def test_first_winning_trade_stops_for_day(self):
        state = default_state()
        state["daily_entry_count"] = 1
        state["position"] = self.position(entry_cost=9.0)
        _close_position(state, 110.0, "take_profit")
        self.assertTrue(state["daily_trade_stop"])
        self.assertEqual(state["daily_wins"], 1)

    def test_first_loss_allows_one_more_entry(self):
        state = default_state()
        state["day"] = "2026-12-04"
        state["day_start_equity"] = 100.0
        state["daily_entry_count"] = 1
        state["position"] = self.position(entry_cost=10.01)
        _close_position(state, 90.0, "stop_loss")
        self.assertFalse(state["daily_trade_stop"])
        self.assertEqual(state["daily_losses"], 1)

        hourly, fifteen, five = candle_rows()
        five[-1][0] = int(datetime(2026, 12, 4, 15, 55, tzinfo=timezone.utc).timestamp() * 1000)
        with patch.dict("os.environ", {"TRADENURO_SESSION_START_PK": "21:00"}), \
             patch("tradenuro.day_paper_service.evaluate_day_setup",
                   return_value={"action": "BUY", "atr": 1.0, "setup": "retry"}):
            event = process_closed_candle(state, hourly, fifteen, five, 100.0)
        self.assertEqual(event["event"], "PAPER_BUY")
        self.assertEqual(state["daily_entry_count"], 2)

    def test_entries_are_blocked_outside_pk_session(self):
        state = default_state()
        hourly, fifteen, five = candle_rows()
        # This completed candle closes at 22:00 PKT, outside the [21:00, 22:00) window.
        five[-1][0] = int(datetime(2026, 12, 4, 16, 55, tzinfo=timezone.utc).timestamp() * 1000)
        with patch.dict("os.environ", {"TRADENURO_SESSION_START_PK": "21:00"}), \
             patch("tradenuro.day_paper_service.evaluate_day_setup",
                   return_value={"action": "BUY", "atr": 1.0, "setup": "outside"}):
            event = process_closed_candle(state, hourly, fifteen, five, 100.0)
        self.assertNotEqual(event["event"], "PAPER_BUY")
        self.assertEqual(state["daily_entry_count"], 0)

    def test_daily_counter_resets_at_pk_midnight(self):
        state = default_state()
        state["day"] = "2026-12-04"
        state["daily_entry_count"] = 2
        state["daily_trade_stop"] = True
        state["last_candle_time"] = int(datetime(2026, 12, 4, 18, 50, tzinfo=timezone.utc).timestamp() * 1000)
        state["last_candle_close"] = 100.0
        hourly, fifteen, five = candle_rows()
        five[-1][0] = int(datetime(2026, 12, 4, 18, 55, tzinfo=timezone.utc).timestamp() * 1000)
        process_closed_candle(state, hourly, fifteen, five, 100.0)
        self.assertEqual(state["day"], "2026-12-05")
        self.assertEqual(state["daily_entry_count"], 0)
        self.assertFalse(state["daily_trade_stop"])

    def test_second_trade_result_stops_for_day(self):
        state = default_state()
        state["daily_entry_count"] = 2
        state["position"] = self.position(entry_cost=10.01)
        _close_position(state, 90.0, "stop_loss")
        self.assertTrue(state["daily_trade_stop"])


if __name__ == "__main__":
    unittest.main()
