import unittest
from tradenuro.config import Settings
from tradenuro.risk import make_plan, daily_loss_locked
from tradenuro.strategy import ema, rsi, signal

class SafetyTests(unittest.TestCase):
    def test_live_mode_fails_closed(self):
        with self.assertRaises(ValueError):
            Settings(paper_mode=False, live_trading_enabled=True).validate()
    def test_default_risk_plan_respects_position_cap(self):
        plan = make_plan(100, 50000)
        self.assertLessEqual(plan.quantity*plan.entry, 25.000001)
        self.assertLessEqual(plan.risk_usdt, 0.5)
    def test_daily_loss_lock(self):
        self.assertTrue(daily_loss_locked(100, 98))
        self.assertFalse(daily_loss_locked(100, 99))
    def test_indicators(self):
        values = list(range(1, 31))
        self.assertEqual(len(ema(values, 9)), len(values))
        self.assertGreaterEqual(rsi(values), 0)
        self.assertLessEqual(rsi(values), 100)
    def test_insufficient_history_holds(self):
        self.assertEqual(signal([1,2,3]), "HOLD")

if __name__ == "__main__":
    unittest.main()
