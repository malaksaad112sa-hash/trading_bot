import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from tradenuro.day_backtest import run_day_backtest, walk_forward_day_report, _in_entry_session


def series(n, interval, start=0, price=100.0):
    out = []
    for i in range(n):
        p = price + (i % 100) * 0.01
        out.append([start + i * interval, p, p + 0.2, p - 0.2, p, 1000.0])
    return out


class DayBacktestTests(unittest.TestCase):
    def inputs(self, days=4):
        start = int(datetime(2026, 12, 1, 0, 0, tzinfo=timezone.utc).timestamp() * 1000)
        return (series(days * 24 + 70, 3_600_000, start),
                series(days * 96 + 100, 900_000, start),
                series(days * 288, 300_000, start))

    def test_rejects_gapped_candles(self):
        h, m15, m5 = self.inputs()
        m5[10][0] += 300_000
        with self.assertRaisesRegex(ValueError, "gap-free"):
            run_day_backtest(h, m15, m5)

    def test_rejects_invalid_ohlc(self):
        h, m15, m5 = self.inputs()
        m5[20][2] = 1.0
        with self.assertRaisesRegex(ValueError, "Invalid OHLCV"):
            run_day_backtest(h, m15, m5)

    def test_flat_hold_strategy_has_no_trades_and_is_paper_only(self):
        h, m15, m5 = self.inputs()
        with patch("tradenuro.day_backtest.evaluate_day_setup", return_value={"action": "HOLD"}):
            result = run_day_backtest(h, m15, m5)
        self.assertEqual(result["closed_trades"], 0)
        self.assertFalse(result["live_orders"])
        self.assertIn("0.10% fee", result["fees_and_slippage"])
        self.assertEqual(result["entry_session"], "21:00-22:00 Asia/Karachi (PKT), based on completed 5m signal candle close")

    def test_buy_signal_only_enters_in_pk_session(self):
        h, m15, m5 = self.inputs()
        with patch("tradenuro.day_backtest.evaluate_day_setup",
                   return_value={"action": "BUY", "atr": 0.5}):
            result = run_day_backtest(h, m15, m5)
        self.assertGreater(result["entries"], 0)
        self.assertTrue(result["all_entries_inside_session"])

    def test_daily_retry_rule_caps_entries_after_two_closes(self):
        h, m15, m5 = self.inputs(days=2)
        session_calls = {"n": 0}

        def signals(hourly, fifteen, five):
            close_time = int(five[-1][0]) + 300_000
            if not _in_entry_session(close_time):
                return {"action": "HOLD"}
            session_calls["n"] += 1
            return {"action": "BUY" if session_calls["n"] % 2 else "EXIT", "atr": 0.5}

        with patch("tradenuro.day_backtest.evaluate_day_setup", side_effect=signals):
            result = run_day_backtest(h, m15, m5)
        self.assertEqual(result["entries"], 2)
        self.assertEqual(result["closed_trades"], 2)

    def test_holdout_report_is_chronological_and_available(self):
        h, m15, m5 = self.inputs(days=6)
        with patch("tradenuro.day_backtest.evaluate_day_setup", return_value={"action": "HOLD"}):
            result = walk_forward_day_report(h, m15, m5)
        self.assertTrue(result["available"])
        self.assertIn("final 30%", result["interpretation"])


if __name__ == "__main__":
    unittest.main()
