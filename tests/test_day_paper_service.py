import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tradenuro.session_rules import entry_allowed, session_window_open, pakistan_day
from datetime import datetime, timezone, timedelta

from tradenuro.day_paper_service import (
    default_state, load_state, save_state, process_closed_candle,
    kill_switch_active, fetch_closed_candles, validate_fresh_5m_candles
)

def candles(n, interval, start=0, price=100.0):
    rows = []
    for i in range(n):
        p = price + i * 0.01
        rows.append([start + i * interval, p, p + 0.2, p - 0.2, p, 1000.0])
    return rows

class DayPaperServiceTests(unittest.TestCase):
    def test_daily_attempt_rule_allows_second_only_after_first_loss(self):
        self.assertTrue(entry_allowed(0, None))
        self.assertTrue(entry_allowed(1, -0.25))
        self.assertFalse(entry_allowed(1, 0.01))
        self.assertFalse(entry_allowed(1, 0.0))
        self.assertFalse(entry_allowed(2, -1.0))

    def test_session_is_exactly_one_hour_in_pakistan_time_and_fails_closed(self):
        pkt = timezone(timedelta(hours=5))
        with patch.dict("os.environ", {"TRADENURO_SESSION_START_PK": "10:00"}):
            self.assertTrue(session_window_open(datetime(2026, 1, 1, 10, 0, tzinfo=pkt)))
            self.assertTrue(session_window_open(datetime(2026, 1, 1, 10, 59, tzinfo=pkt)))
            self.assertFalse(session_window_open(datetime(2026, 1, 1, 11, 0, tzinfo=pkt)))
        with patch.dict("os.environ", {}, clear=True):
            self.assertFalse(session_window_open(datetime(2026, 1, 1, 10, 30, tzinfo=pkt)))

    def test_day_key_uses_pakistan_midnight(self):
        # 19:30 UTC is 00:30 on the following calendar day in Pakistan.
        stamp = int(datetime(2026, 1, 1, 19, 30, tzinfo=timezone.utc).timestamp() * 1000)
        self.assertEqual(pakistan_day(stamp), "2026-01-02")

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


    def test_stale_5m_market_data_fails_closed(self):
        with self.assertRaisesRegex(RuntimeError, "Stale 5m market data"):
            validate_fresh_5m_candles([[0, 100, 101, 99, 100, 1]], 22 * 60_000)

    def test_future_5m_candle_fails_closed(self):
        with self.assertRaisesRegex(RuntimeError, "in the future"):
            validate_fresh_5m_candles([[1_000_000, 100, 101, 99, 100, 1]], 1_100_000)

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


    def test_invalid_second_attempt_state_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad-attempts.json"
            state = default_state()
            state["day_entry_count"] = 2
            state["daily_entry_count"] = 2
            state["first_trade_net_pnl"] = 0.01
            path.write_text(json.dumps(state), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "first-trade net loss"):
                load_state(path)

    def test_invalid_open_position_state_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad-position.json"
            state = default_state()
            state["position"] = {
                "qty": 0.01, "entry_fill": 100.0, "entry_cost": 1.01,
                "stop": 101.0, "target": 102.0, "opened_at": 1000
            }
            path.write_text(json.dumps(state), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "position violates"):
                load_state(path)

    def test_kraken_feed_rejects_non_btc_symbol(self):
        with patch("tradenuro.day_paper_service.DATA_PROVIDER", "kraken"):
            with self.assertRaisesRegex(ValueError, "BTC/USDT only"):
                fetch_closed_candles(symbol="ETHUSDT")

    def test_state_symbol_mismatch_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "wrong-symbol.json"
            state = default_state()
            state["symbol"] = "ETHUSDT"
            path.write_text(json.dumps(state), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "symbol mismatch"):
                load_state(path)

    def test_end_to_end_second_attempt_only_after_first_trade_loss(self):
        h, m15, m5 = self.inputs()
        state = default_state()
        m5[-1][0] = int(datetime(2026, 12, 4, 15, 55, tzinfo=timezone.utc).timestamp() * 1000)
        with patch.dict("os.environ", {"TRADENURO_SESSION_START_PK": "21:00"}), \
             patch("tradenuro.day_paper_service.evaluate_day_setup",
                   return_value={"action": "BUY", "atr": 1.0, "setup": "test"}):
            first = process_closed_candle(state, h, m15, m5, 100.0)
            self.assertEqual(first["event"], "PAPER_BUY")
            self.assertEqual(state["day_entry_count"], 1)

            m5[-1][0] += 300_000
            m5[-1][3] = 97.5
            m5[-1][4] = 98.0
            loss = process_closed_candle(state, h, m15, m5, 98.0)
            self.assertEqual(loss["event"], "PAPER_EXIT")
            self.assertLess(state["first_trade_net_pnl"], 0)

            m5[-1][0] += 300_000
            m5[-1][3] = 98.1
            m5[-1][2] = 99.0
            m5[-1][4] = 98.5
            second = process_closed_candle(state, h, m15, m5, 98.5)
            self.assertEqual(second["event"], "PAPER_BUY")
            self.assertEqual(state["day_entry_count"], 2)

            m5[-1][0] += 300_000
            m5[-1][4] = 98.6
            third = process_closed_candle(state, h, m15, m5, 98.6)
            self.assertNotEqual(third["event"], "PAPER_BUY")
            self.assertEqual(state["day_entry_count"], 2)

    def test_end_to_end_first_trade_win_blocks_second_attempt(self):
        h, m15, m5 = self.inputs()
        state = default_state()
        m5[-1][0] = int(datetime(2026, 12, 4, 15, 55, tzinfo=timezone.utc).timestamp() * 1000)
        with patch.dict("os.environ", {"TRADENURO_SESSION_START_PK": "21:00"}), \
             patch("tradenuro.day_paper_service.evaluate_day_setup",
                   return_value={"action": "BUY", "atr": 1.0, "setup": "test"}):
            first = process_closed_candle(state, h, m15, m5, 100.0)
            self.assertEqual(first["event"], "PAPER_BUY")

            m5[-1][0] += 300_000
            m5[-1][2] = 105.0
            m5[-1][4] = 104.0
            win = process_closed_candle(state, h, m15, m5, 104.0)
            self.assertEqual(win["event"], "PAPER_EXIT")
            self.assertGreater(state["first_trade_net_pnl"], 0)

            m5[-1][0] += 300_000
            m5[-1][2] = 101.0
            m5[-1][3] = 98.0
            m5[-1][4] = 100.0
            blocked = process_closed_candle(state, h, m15, m5, 100.0)
            self.assertNotEqual(blocked["event"], "PAPER_BUY")
            self.assertEqual(state["day_entry_count"], 1)

    def test_mark_price_rejects_non_finite_values(self):
        from tradenuro.day_paper_service import fetch_mark_price
        for bad in ("nan", "inf", "-inf"):
            with patch("tradenuro.day_paper_service._request_json", return_value={"price": bad}):
                with self.assertRaisesRegex(ValueError, "finite and positive"):
                    fetch_mark_price()

    def test_process_rejects_bad_mark_or_candle_without_mutating_state(self):
        h, m15, m5 = self.inputs()
        for bad_mark, mutate_candle in (
            (float("nan"), lambda row: None),
            (100.0, lambda row: row.__setitem__(4, float("nan"))),
            (100.0, lambda row: row.__setitem__(2, 90.0)),
        ):
            state = default_state()
            before = copy.deepcopy(state)
            rows = copy.deepcopy(m5)
            mutate_candle(rows[-1])
            with self.assertRaises(ValueError):
                process_closed_candle(state, h, m15, rows, bad_mark)
            self.assertEqual(state, before)

    def test_load_state_normalizes_numeric_strings_and_rejects_non_dict_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state.json"
            state = default_state()
            state.update({"cash": "89.99", "day_start_equity": "100", "realized_pnl": "0"})
            state["position"] = {
                "qty": "0.1", "entry_fill": "100", "entry_cost": "10.01",
                "stop": "90", "target": "120", "opened_at": 0,
            }
            path.write_text(json.dumps(state), encoding="utf-8")
            loaded = load_state(path)
            self.assertEqual(loaded["cash"], 89.99)
            for value in (loaded["cash"], loaded["day_start_equity"], loaded["position"]["qty"]):
                self.assertIs(type(value), float)

            path.write_text("123", encoding="utf-8")
            with self.assertRaises(ValueError):
                load_state(path)

    def test_gap_open_exit_prices_match_backtest_model(self):
        h, m15, m5 = self.inputs()
        state = default_state()
        state["position"] = {
            "qty": 0.1, "entry_fill": 100.0, "entry_cost": 10.01,
            "stop": 100.0, "target": 120.0, "opened_at": 0,
        }
        row = m5[-1]
        row[1], row[2], row[3], row[4] = 90.0, 95.0, 88.0, 92.0
        event = process_closed_candle(state, h, m15, m5, 92.0, allow_entries=False)
        self.assertEqual(event["reason"], "stop_loss")
        self.assertEqual(event["fill"], round(90.0 * (1 - 0.0005), 8))

        state = default_state()
        state["position"] = {
            "qty": 0.1, "entry_fill": 100.0, "entry_cost": 10.01,
            "stop": 90.0, "target": 110.0, "opened_at": 0,
        }
        row[1], row[2], row[3], row[4] = 115.0, 116.0, 112.0, 114.0
        event = process_closed_candle(state, h, m15, m5, 114.0, allow_entries=False)
        self.assertEqual(event["reason"], "take_profit")
        self.assertEqual(event["fill"], round(115.0 * (1 - 0.0005), 8))

    def test_midnight_exit_uses_last_prior_day_close_and_returns_exit_event(self):
        h, m15, _ = self.inputs()
        boundary_open = int(datetime(2026, 1, 1, 18, 55, tzinfo=timezone.utc).timestamp() * 1000)
        five = candles(20, 300_000, start=boundary_open - 19 * 300_000)
        five[-2] = [boundary_open, 100.5, 101.2, 100.4, 101.0, 10.0]
        five[-1] = [boundary_open + 300_000, 101.0, 102.2, 100.8, 102.0, 10.0]

        state = default_state()
        state.update({
            "day": "2026-01-01", "last_candle_close": 90.0,
            "last_candle_time": boundary_open - 300_000, "cash": 50.0,
        })
        state["position"] = {
            "qty": 0.5, "entry_fill": 100.0, "entry_cost": 50.05,
            "stop": 50.0, "target": 200.0, "opened_at": boundary_open - 3_600_000,
        }
        with patch.dict("os.environ", {"TRADENURO_SESSION_START_PK": "21:00"}):
            event = process_closed_candle(state, h, m15, five, 102.0, allow_entries=False)
        self.assertEqual(event["reason"], "pkt_day_end")
        self.assertEqual(event["fill"], round(101.0 * (1 - 0.0005), 8))
        self.assertEqual(state["last_event"], "PAPER_EXIT")
        self.assertEqual(state["day"], "2026-01-02")
        self.assertIsNone(state["position"])

if __name__ == "__main__":
    unittest.main()
