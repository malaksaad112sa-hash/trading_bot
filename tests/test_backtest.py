import unittest
from tradenuro.backtest import run_backtest, walk_forward_report, _signal, _indicators

def rising_candles(n=360):
    rows=[]
    price=100.0
    for i in range(n):
        price *= 1.001
        rows.append([i*3_600_000, price*0.999, price*1.002,
                     price*0.998, price, 1000.0])
    return rows

class BacktestTests(unittest.TestCase):
    def test_requires_warmup_history(self):
        with self.assertRaises(ValueError):
            run_backtest(rising_candles(100))

    def test_report_is_paper_only_and_has_cost_model(self):
        report=run_backtest(rising_candles())
        self.assertFalse(report["live_orders"])
        self.assertIn("slippage", report["fees_and_slippage"])
        self.assertIn("max_drawdown_pct", report)
        self.assertIn("buy_hold_return_pct", report)

    def test_indicator_arrays_match_input_length(self):
        candles=rising_candles()
        data=_indicators(candles)
        self.assertEqual(len(data[0]),len(candles))
        self.assertEqual(len(data[3]),len(candles))

    def test_no_signal_before_strategy_warmup(self):
        candles=rising_candles()
        data=_indicators(candles)
        action,_=_signal(100,data,candles)
        self.assertEqual(action,"HOLD")

    def test_invalid_cash_rejected(self):
        with self.assertRaises(ValueError):
            run_backtest(rising_candles(),0)

    def test_chronological_holdout_is_reported(self):
        report=walk_forward_report(rising_candles(900))
        self.assertTrue(report["available"])
        self.assertGreater(report["test_candles_including_warmup"],220)
        self.assertIn("test_max_drawdown_pct",report)

if __name__ == "__main__":
    unittest.main()
