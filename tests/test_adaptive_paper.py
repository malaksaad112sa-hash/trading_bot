import os,tempfile,unittest\nfrom datetime import datetime,timezone
from unittest.mock import patch
from tradenuro.adaptive_strategy import atr,evaluate
from tradenuro.paper_engine import process_candle,equity

def sample_candles(n=230):
    out=[]
    price=100.0
    for i in range(n):
        price+=0.12
        out.append([i*900000,price-0.1,price+0.2,price-0.2,price,1000.0])
    return out

class AdaptivePaperTests(unittest.TestCase):
    def test_atr_positive(self):
        self.assertGreater(atr(sample_candles()),0)
    def test_strategy_waits_for_history(self):
        self.assertEqual(evaluate(sample_candles(100))["action"],"HOLD")
    def test_paper_engine_never_creates_position_without_setup(self):
        state={"cash":100.0,"position":None,"day":"1970-01-01",
               "day_start_equity":100.0,"locked":False,"trades":0,"realized_pnl":0.0,"last_candle_time":None}
        with patch("tradenuro.paper_engine.evaluate",return_value={"action":"HOLD","reason":"test"}):
            event=process_candle(state,sample_candles())
        self.assertEqual(event["event"],"HOLD")
        self.assertIsNone(state["position"])
    def test_daily_loss_lock(self):
        state={"cash":97.0,"position":None,"day":"1970-01-01",
               "day_start_equity":100.0,"locked":False,"trades":0,"realized_pnl":0.0}
        process_candle(state,sample_candles())
        self.assertTrue(state["locked"])

if __name__=="__main__":
    unittest.main()
