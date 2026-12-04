import unittest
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
        state["daily_entry_count"] = 1
        state["position"] = self.position(entry_cost=10.01)
        _close_position(state, 90.0, "stop_loss")
        self.assertFalse(state["daily_trade_stop"])
        self.assertEqual(state["daily_losses"], 1)

        hourly, fifteen, five = candle_rows()
        five[-1][0] += 300_000
        with patch("tradenuro.day_paper_service.evaluate_day_setup",
                   return_value={"action": "BUY", "atr": 1.0, "setup": "retry"}):
            event = process_closed_candle(state, hourly, fifteen, five, 100.0)
        self.assertEqual(event["event"], "PAPER_BUY")
        self.assertEqual(state["daily_entry_count"], 2)

    def test_second_trade_result_stops_for_day(self):
        state = default_state()
        state["daily_entry_count"] = 2
        state["position"] = self.position(entry_cost=10.01)
        _close_position(state, 90.0, "stop_loss")
        self.assertTrue(state["daily_trade_stop"])


if __name__ == "__main__":
    unittest.main()
