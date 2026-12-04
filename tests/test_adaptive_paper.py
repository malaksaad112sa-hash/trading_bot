import unittest
from datetime import datetime, timezone
from unittest.mock import patch
from tradenuro.adaptive_strategy import atr, evaluate
from tradenuro.paper_engine import process_candle

def sample_candles(n=230):
    out=[]
    price=100.0
    for i in range(n):
        price+=0.12
        out.append([i*900000,price-0.1,price+0.2,price-0.2,price,1000.0])
    return out

class AdaptivePaperTests(unittest.TestCase):
    def initial_state(self, cash=100.0):
        candles=sample_candles()
        day=datetime.fromtimestamp(candles[-1][0]/1000,tz=timezone.utc).date().isoformat()
        return {"cash":cash,"position":None,"day":day,"day_start_equity":100.0,
                "locked":False,"trades":0,"realized_pnl":0.0,"last_candle_time":None}

    def test_atr_positive(self):
        self.assertGreater(atr(sample_candles()),0)

    def test_strategy_waits_for_history(self):
        self.assertEqual(evaluate(sample_candles(100))["action"],"HOLD")

    def test_paper_engine_never_creates_position_without_setup(self):
        state=self.initial_state()
        with patch("tradenuro.paper_engine.evaluate",return_value={"action":"HOLD","reason":"test"}):
            event=process_candle(state,sample_candles())
        self.assertEqual(event["event"],"HOLD")
        self.assertIsNone(state["position"])

    def test_confirmed_breakout_opens_capped_paper_position(self):
        candles=sample_candles()
        last=candles[-1]
        last[1],last[2],last[3],last[4],last[5]=129.9,130.2,129.8,130.0,2000.0
        self.assertEqual(evaluate(candles)["action"],"BUY")
        state=self.initial_state()
        event=process_candle(state,candles)
        self.assertEqual(event["event"],"BUY")
        self.assertIsNotNone(state["position"])
        self.assertLessEqual(state["position"]["qty"]*state["position"]["entry"],25.000001)

    def test_daily_loss_lock(self):
        state=self.initial_state(cash=97.0)
        process_candle(state,sample_candles())
        self.assertTrue(state["locked"])

    def test_duplicate_candle_is_ignored(self):
        state=self.initial_state()
        candles=sample_candles()
        state["last_candle_time"]=candles[-1][0]
        self.assertEqual(process_candle(state,candles)["event"],"DUPLICATE_CANDLE_IGNORED")

if __name__=="__main__":
    unittest.main()
