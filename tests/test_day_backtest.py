import unittest
from unittest.mock import patch

from tradenuro.day_backtest import run_day_backtest, walk_forward_day_report


def series(n, interval, start=0, price=100.0):
    out = []
    for i in range(n):
        p = price + (i % 100) * 0.01
        out.append([start + i * interval, p, p + 0.2, p - 0.2, p, 1000.0])
    return out


class DayBacktestTests(unittest.TestCase):
    def inputs(self, days=4):
        return (series(days * 24 + 70, 3_600_000),
                series(days * 96 + 100, 900_000),
                series(days * 288, 300_000))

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

    def test_rejects_non_finite_ohlcv(self):
        h, m15, m5 = self.inputs()
        m5[20][4] = float("nan")
        with self.assertRaisesRegex(ValueError, "Non-finite OHLCV"):
            run_day_backtest(h, m15, m5)

    def test_flat_hold_strategy_has_no_trades_and_is_paper_only(self):
        h, m15, m5 = self.inputs()
        with patch("tradenuro.day_backtest.evaluate_day_setup", return_value={"action": "HOLD"}):
            result = run_day_backtest(h, m15, m5)
        self.assertEqual(result["closed_trades"], 0)
        self.assertFalse(result["live_orders"])
        self.assertIn("0.10% fee", result["fees_and_slippage"])

    def test_buy_signal_uses_next_bar_open_and_closes_same_day(self):
        h, m15, m5 = self.inputs()
        calls = {"n": 0}
        def signal(*args):
            calls["n"] += 1
            return {"action": "BUY", "atr": 0.5}
        with patch("tradenuro.day_backtest.evaluate_day_setup", side_effect=signal):
            result = run_day_backtest(h, m15, m5)
        self.assertGreater(result["entries"], 0)
        self.assertGreater(result["closed_trades"], 0)
        # The simulator applies the same daily attempt cap as the paper service.
        self.assertLessEqual(result["max_entries_per_pkt_day"], 2)
        for day, count in result["daily_entry_counts"].items():
            self.assertLessEqual(count, 2)
            if count == 2:
                self.assertLess(result["daily_first_trade_net_pnl_usdt"][day], 0)
        self.assertFalse(result["live_orders"])

    def test_invalid_pkt_session_fails_closed(self):
        h, m15, m5 = self.inputs()
        with patch.dict("os.environ", {"TRADENURO_SESSION_START_PK": "25:99"}), \
             patch("tradenuro.day_backtest.evaluate_day_setup",
                   return_value={"action": "BUY", "atr": 0.5}):
            result = run_day_backtest(h, m15, m5)
        self.assertEqual(result["entries"], 0)

    def test_holdout_report_is_chronological_and_available(self):
        h, m15, m5 = self.inputs(days=6)
        with patch("tradenuro.day_backtest.evaluate_day_setup", return_value={"action": "HOLD"}):
            result = walk_forward_day_report(h, m15, m5)
        self.assertTrue(result["available"])
        self.assertIn("final 30%", result["interpretation"])


if __name__ == "__main__":
    unittest.main()
