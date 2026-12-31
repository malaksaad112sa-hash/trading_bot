import unittest
from unittest.mock import patch

from tradenuro.day_backtest import (run_day_backtest, walk_forward_day_report,\n                                    session_comparison_report)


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
        self.assertEqual(len(result["diagnostics"]["one_hour_window_signal_counts"]), 24)
        self.assertEqual(
            sum(result["diagnostics"]["one_hour_window_signal_counts"].values()),
            result["diagnostics"]["evaluated_signals"],
        )
        # The simulator applies the same daily attempt cap as the paper service.
        self.assertLessEqual(result["max_entries_per_pkt_day"], 30)
        for count in result["daily_entry_counts"].values():
            self.assertLessEqual(count, 30)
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


    def test_session_comparison_selects_on_training_and_tests_only_one_holdout(self):
        h, m15, m5 = self.inputs(days=6)
        calls = []

        def fake_backtest(hourly, fifteen, five, starting_cash=100.0,
                          trade_start_at_ms=None, session_start_pk=None):
            calls.append((session_start_pk, trade_start_at_ms))
            if trade_start_at_ms is not None:
                return {
                    "net_return_pct": 1.2, "buy_hold_return_pct": -2.0,
                    "max_drawdown_pct": 0.8, "closed_trades": 3,
                    "win_rate_pct": 66.7, "profit_factor": 1.4,
                    "warmup_candles_skipped": 720,
                }
            if session_start_pk == "03:00":
                return {"entries": 12, "closed_trades": 12, "net_return_pct": 4.0,
                        "max_drawdown_pct": 1.5, "win_rate_pct": 58.3,
                        "profit_factor": 1.5}
            return {"entries": 0, "closed_trades": 0, "net_return_pct": 0.0,
                    "max_drawdown_pct": 0.0, "win_rate_pct": 0.0,
                    "profit_factor": 0.0}

        with patch("tradenuro.day_backtest.run_day_backtest", side_effect=fake_backtest):
            result = session_comparison_report(h, m15, m5)

        self.assertTrue(result["available"])
        self.assertEqual(len(result["sessions"]), 24)
        self.assertEqual(result["selected_session_start_pk"], "03:00")
        self.assertEqual(result["selected_session_holdout"]["net_return_pct"], 1.2)
        self.assertEqual(len(calls), 25)
        self.assertEqual(sum(1 for _, cutoff in calls if cutoff is not None), 1)
        self.assertFalse(any(cutoff is not None and session != "03:00"
                             for session, cutoff in calls))

    def test_session_comparison_does_not_select_thin_or_unprofitable_training_candidate(self):
        h, m15, m5 = self.inputs(days=6)
        with patch("tradenuro.day_backtest.run_day_backtest", return_value={
            "entries": 3, "closed_trades": 3, "net_return_pct": 8.0,
            "max_drawdown_pct": 1.0, "win_rate_pct": 100.0, "profit_factor": 2.0
        }) as mocked:
            result = session_comparison_report(h, m15, m5)
        self.assertEqual(mocked.call_count, 24)
        self.assertIsNone(result["selected_session_start_pk"])
        self.assertIsNone(result["selected_session_holdout"])



if __name__ == "__main__":
    unittest.main()
