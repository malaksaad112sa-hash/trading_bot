import unittest

from tradenuro.strategy_research import breakout, pullback, trend_following, compare_families
from tradenuro import day_backtest


def series(n, interval, start=0, price=100.0):
    rows = []
    for i in range(n):
        p = price + (i % 80) * 0.01
        rows.append([start + i * interval, p, p + 0.2, p - 0.2, p, 1000.0])
    return rows


class StrategyResearchTests(unittest.TestCase):
    def inputs(self, days=7):
        return (
            series(days * 24 + 80, 3_600_000),
            series(days * 96 + 120, 900_000),
            series(days * 288, 300_000),
        )

    def test_each_family_returns_a_valid_action(self):
        h, m15, m5 = self.inputs()
        for evaluator in (trend_following, breakout, pullback):
            result = evaluator(h[-200:], m15[-100:], m5[-30:])
            self.assertIn(result["action"], {"BUY", "EXIT", "HOLD"})

    def test_comparison_runs_all_families_and_restores_baseline(self):
        h, m15, m5 = self.inputs()
        original = day_backtest.evaluate_day_setup
        report = compare_families(h, m15, m5)
        self.assertIs(day_backtest.evaluate_day_setup, original)
        self.assertEqual(set(report["families"]), {"baseline", "trend", "breakout", "pullback"})
        self.assertFalse(report["live_orders"])
        for item in report["families"].values():
            self.assertIn("full_sample", item)
            self.assertIn("chronological_holdout", item)


if __name__ == "__main__":
    unittest.main()
