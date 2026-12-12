import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tradenuro.session_rules import entry_allowed, session_window_open, pakistan_day\nfrom datetime import datetime, timezone, timedelta\n\nfrom tradenuro.day_paper_service import (
    default_state, load_state, save_state, process_closed_candle,
    kill_switch_active, fetch_closed_candles
)

def candles(n, interval, start=0, price=100.0):
    rows = []
    for i in range(n):
        p = price + i * 0.01
        rows.append([start + i * interval, p, p + 0.2, p - 0.2, p, 1000.0])
    return rows

class DayPaperServiceTests(unittest.TestCase):\n    def test_daily_attempt_rule_allows_second_only_after_first_loss(self):\n        self.assertTrue(entry_allowed(0, None))\n        self.assertTrue(entry_allowed(1, -0.25))\n        self.assertFalse(entry_allowed(1, 0.01))\n        self.assertFalse(entry_allowed(1, 0.0))\n        self.assertFalse(entry_allowed(2, -1.0))\n\n    def test_session_is_exactly_one_hour_in_pakistan_time_and_fails_closed(self):\n        pkt = timezone(timedelta(hours=5))\n        with patch.dict("os.environ", {"TRADENURO_SESSION_START_PK": "10:00"}):\n            self.assertTrue(session_window_open(datetime(2026, 1, 1, 10, 0, tzinfo=pkt)))\n            self.assertTrue(session_window_open(datetime(2026, 1, 1, 10, 59, tzinfo=pkt)))\n            self.assertFalse(session_window_open(datetime(2026, 1, 1, 11, 0, tzinfo=pkt)))\n        with patch.dict("os.environ", {}, clear=True):\n            self.assertFalse(session_window_open(datetime(2026, 1, 1, 10, 30, tzinfo=pkt)))\n\n    def test_day_key_uses_pakistan_midnight(self):\n        # 19:30 UTC is 00:30 on the following calendar day in Pakistan.\n        stamp = int(datetime(2026, 1, 1, 19, 30, tzinfo=timezone.utc).timestamp() * 1000)\n        self.assertEqual(pakistan_day(stamp), "2026-01-02")\n
    def inputs(self):
        return (candles(70, 3_600_000), candles(120, 900_000),
                candles(100, 300_000))

    def test_paper_state_persists_and_recovers(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state.json"
            state = default_state()
            state["cash"] = 97.25
            save_state(state, path)
            self.assertEqual(load_state(path)["cash"], 97.25)

    def test_duplicate_closed_candle_is_idempotent(self):
        h, m15, m5 = self.inputs()
        state = default_state()
        mark = m5[-1][4]
        first = process_closed_candle(state, h, m15, m5, mark)
        second = process_closed_candle(state, h, m15, m5, mark)
        self.assertEqual(second["event"], "DUPLICATE_CANDLE_IGNORED")
        self.assertEqual(state["last_candle_time"], m5[-1][0])

    def test_kill_switch_disables_entries(self):
        h, m15, m5 = self.inputs()
        state = default_state()
        with patch("tradenuro.day_paper_service.evaluate_day_setup",
                   return_value={"action": "BUY", "atr": 1.0, "setup": "test"}):
            event = process_closed_candle(state, h, m15, m5, m5[-1][4],
                                          allow_entries=False)
        self.assertNotEqual(event["event"], "PAPER_BUY")
        self.assertIsNone(state["position"])

    def test_daily_loss_lock_blocks_new_entries(self):
        h, m15, m5 = self.inputs()
        state = default_state()
        from tradenuro.day_paper_service import utc_day
        state["day"] = utc_day(m5[-1][0])
        state["cash"] = 97.0
        state["day_start_equity"] = 100.0
        with patch("tradenuro.day_paper_service.evaluate_day_setup",
                   return_value={"action": "BUY", "atr": 1.0}):
            event = process_closed_candle(state, h, m15, m5, m5[-1][4])
        self.assertNotEqual(event["event"], "PAPER_BUY")
        self.assertTrue(state["daily_locked"])

    def test_stop_wins_if_stop_and_target_hit_same_candle(self):
        h, m15, m5 = self.inputs()
        state = default_state()
        state["day"] = "1970-01-01"
        state["position"] = {
            "qty": 0.1, "entry_fill": 100.0, "entry_cost": 10.01,
            "stop": 100.0, "target": 101.0, "opened_at": 0, "setup": "test"
        }
        m5[-1][3] = 99.0
        m5[-1][2] = 102.0
        event = process_closed_candle(state, h, m15, m5, 100.5)
        self.assertEqual(event["event"], "PAPER_EXIT")
        self.assertEqual(event["reason"], "stop_loss")
        self.assertIsNone(state["position"])

    def test_unclosed_candle_is_excluded(self):
        raw = [
            [0, "100", "101", "99", "100", "10", 299999],
            [300000, "100", "101", "99", "100", "10", 599999],
        ]
        with patch("tradenuro.day_paper_service._request_json", return_value=raw):
            got = fetch_closed_candles(interval="5m", now_ms=500000)
        self.assertEqual([row[0] for row in got], [0])


    def test_kraken_public_ohlc_is_normalized_and_closed_only(self):
        raw = {"error": [], "result": {"XXBTZUSDT": [
            [0, "100", "101", "99", "100", "99.5", "10", 5],
            [300, "100", "101", "99", "100", "99.5", "12", 6],
        ], "last": 600}}
        with patch("tradenuro.day_paper_service.DATA_PROVIDER", "kraken"), \
             patch("tradenuro.day_paper_service._request_json", return_value=raw):
            got = fetch_closed_candles(interval="5m", now_ms=500000)
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0], [0, 100.0, 101.0, 99.0, 100.0, 10.0])

    def test_kraken_ticker_reads_last_trade_price(self):
        payload = {"error": [], "result": {"XXBTZUSDT": {"c": ["98765.4", "1.0"]}}}
        with patch("tradenuro.day_paper_service.DATA_PROVIDER", "kraken"), \
             patch("tradenuro.day_paper_service._request_json", return_value=payload):
            from tradenuro.day_paper_service import fetch_mark_price
            self.assertEqual(fetch_mark_price(), 98765.4)

    def test_state_corruption_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.json"
            path.write_text(json.dumps({"cash": 100}), encoding="utf-8")
            with self.assertRaises(ValueError):
                load_state(path)

if __name__ == "__main__":
    unittest.main()
