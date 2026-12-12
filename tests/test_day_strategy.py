import unittest
from tradenuro.day_strategy import evaluate_day_setup


def candles(n, interval_ms, start=0, base=100.0, drift=0.02, volume=1000.0):
    rows = []
    for i in range(n):
        close = base + i * drift
        rows.append([start + i * interval_ms, close - 0.01, close + 0.02,
                     close - 0.02, close, volume])
    return rows


class DayStrategyTests(unittest.TestCase):
    def make_inputs(self):
        # Latest closed candles align at 10:00 UTC: 1h at 09:00,
        # 15m at 09:45 and 5m at 09:55.
        hourly = candles(60, 3_600_000, start=40 * 3_600_000, drift=0.15)
        fifteen = candles(30, 900_000, start=92 * 3_600_000 + 30 * 60_000, drift=0.08)
        five = candles(30, 300_000, start=97 * 3_600_000 + 30 * 60_000, drift=0.025)
        return hourly, fifteen, five

    def test_requires_sufficient_closed_history(self):
        h, m15, m5 = self.make_inputs()
        result = evaluate_day_setup(h[:20], m15, m5)
        self.assertEqual(result["action"], "HOLD")
        self.assertEqual(result["reason"], "insufficient_closed_multitimeframe_history")

    def test_rejects_unsorted_candles(self):
        h, m15, m5 = self.make_inputs()
        m5[-1], m5[-2] = m5[-2], m5[-1]
        self.assertEqual(evaluate_day_setup(h, m15, m5)["reason"],
                         "invalid_or_unsorted_candles")

    def test_ignores_unclosed_hourly_candle(self):
        h, m15, m5 = self.make_inputs()
        # An extreme hourly candle opening at decision time is not yet closed.
        h.append([m5[-1][0] + 300_000, 1, 1_000_000, 1, 999_999, 1_000_000])
        result = evaluate_day_setup(h, m15, m5)
        self.assertNotEqual(result.get("reason"), "invalid_or_unsorted_candles")
        self.assertNotEqual(result.get("action"), "BUY")

    def test_rejects_impossible_ohlc_values(self):
        h, m15, m5 = self.make_inputs()
        m5[-1][2] = m5[-1][1] - 1.0
        result = evaluate_day_setup(h, m15, m5)
        self.assertEqual(result["action"], "HOLD")
        self.assertEqual(result["reason"], "invalid_or_unsorted_candles")

    def test_rejects_non_finite_volume(self):
        h, m15, m5 = self.make_inputs()
        m5[-1][5] = float("nan")
        result = evaluate_day_setup(h, m15, m5)
        self.assertEqual(result["reason"], "invalid_or_unsorted_candles")

    def test_returns_only_supported_actions(self):
        h, m15, m5 = self.make_inputs()
        self.assertIn(evaluate_day_setup(h, m15, m5)["action"],
                      {"BUY", "EXIT", "HOLD"})

    def test_does_not_buy_when_hourly_trend_is_bearish(self):
        h, m15, m5 = self.make_inputs()
        for i, row in enumerate(h):
            close = 200.0 - i * 0.5
            row[1], row[2], row[3], row[4] = close, close + 0.01, close - 0.01, close
        self.assertNotEqual(evaluate_day_setup(h, m15, m5)["action"], "BUY")


if __name__ == "__main__":
    unittest.main()
