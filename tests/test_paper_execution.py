import unittest

from tradenuro.paper_execution import PaperExecution


class PaperExecutionTests(unittest.TestCase):
    def setUp(self):
        self.engine = PaperExecution(fee_rate=0.001)

    def test_partial_entry_fills_aggregate_weighted_average_and_fees(self):
        order = self.engine.submit_entry("entry-1", 2.0, 90.0, 120.0, opened_at_ms=1_000)
        self.engine.apply_fill("entry-1", "fill-a", 0.5, 100.0)
        self.engine.apply_fill("entry-1", "fill-b", 1.5, 102.0)
        self.assertEqual(order.status, "FILLED")
        self.assertAlmostEqual(order.average_fill_price, 101.5)
        self.assertAlmostEqual(self.engine.position.quantity, 2.0)
        self.assertAlmostEqual(self.engine.position.average_entry_price, 101.5)
        self.assertAlmostEqual(self.engine.position.entry_fees_remaining, 0.203)

    def test_duplicate_fill_event_is_idempotent(self):
        order = self.engine.submit_entry("entry-1", 1.0, 90.0, 120.0, opened_at_ms=1_000)
        self.engine.apply_fill("entry-1", "same-event", 1.0, 100.0)
        result = self.engine.apply_fill("entry-1", "same-event", 1.0, 100.0)
        self.assertEqual(result["event"], "DUPLICATE_FILL_IGNORED")
        self.assertAlmostEqual(self.engine.position.quantity, 1.0)

    def test_invalid_entry_fill_does_not_create_empty_position(self):
        self.engine.submit_entry("entry-1", 1.0, 90.0, 120.0)
        with self.assertRaisesRegex(ValueError, "between stop and target"):
            self.engine.apply_fill("entry-1", "bad-price", 1.0, 130.0)
        self.assertIsNone(self.engine.position)

    def test_overfill_is_rejected_without_mutating_state(self):
        self.engine.submit_entry("entry-1", 1.0, 90.0, 120.0)
        with self.assertRaisesRegex(ValueError, "exceeds order"):
            self.engine.apply_fill("entry-1", "too-much", 1.1, 100.0)
        self.assertIsNone(self.engine.position)

    def test_rejected_and_cancelled_orders_are_terminal(self):
        self.engine.submit_entry("entry-1", 1.0, 90.0, 120.0)
        self.assertEqual(self.engine.cancel_order("entry-1")["status"], "CANCELLED")
        self.assertEqual(self.engine.reject_order("entry-1")["status"], "CANCELLED")
        with self.assertRaisesRegex(ValueError, "not fillable"):
            self.engine.apply_fill("entry-1", "late-fill", 1.0, 100.0)

    def test_partial_exit_realizes_proportional_net_pnl(self):
        order = self.engine.submit_entry("entry-1", 2.0, 90.0, 120.0)
        order.stop_price, order.target_price = 90.0, 120.0
        self.engine.apply_fill("entry-1", "entry-fill", 2.0, 100.0)
        exit_order = self.engine.submit_exit("exit-1", 1.0)
        self.engine.apply_fill("exit-1", "exit-half", 1.0, 110.0)
        self.assertEqual(exit_order.status, "FILLED")
        self.assertAlmostEqual(self.engine.position.quantity, 1.0)
        self.assertAlmostEqual(self.engine.realized_pnl, 9.79)

    def test_full_exit_closes_position_and_releases_entry_lock(self):
        order = self.engine.submit_entry("entry-1", 1.0, 90.0, 120.0, opened_at_ms=1_000)
        self.engine.apply_fill("entry-1", "entry-fill", 1.0, 100.0)
        self.engine.submit_exit("exit-1")
        self.engine.apply_fill("exit-1", "exit-fill", 1.0, 110.0)
        self.assertIsNone(self.engine.position)
        self.assertAlmostEqual(self.engine.realized_pnl, 9.79)
        self.engine.submit_entry("entry-2", 1.0, 95.0, 125.0)

    def test_time_barrier_and_stop_first_collision(self):
        order = self.engine.submit_entry("entry-1", 1.0, 90.0, 120.0, opened_at_ms=1_000)
        self.engine.apply_fill("entry-1", "entry-fill", 1.0, 100.0)
        self.assertFalse(self.engine.time_exit_due(5_000, 5_000))
        self.assertTrue(self.engine.time_exit_due(6_000, 5_000))
        self.assertEqual(PaperExecution.protective_exit_reason(89, 121, 90, 120), "stop_loss")
        self.assertEqual(PaperExecution.protective_exit_reason(91, 121, 90, 120), "take_profit")
        self.assertIsNone(PaperExecution.protective_exit_reason(91, 119, 90, 120))

    def test_invalid_inputs_fail_closed(self):
        with self.assertRaises(ValueError):
            self.engine.submit_entry("bad", 1.0, 120.0, 90.0)
        with self.assertRaises(ValueError):
            self.engine.submit_entry("bad", float("nan"), 90.0, 120.0)
        with self.assertRaises(ValueError):
            self.engine.submit_exit("exit-without-position")


    def test_execution_state_round_trip_preserves_partial_fill_and_deduplication(self):
        self.engine.submit_entry("entry-1", 2.0, 90.0, 120.0, opened_at_ms=1000)
        self.engine.apply_fill("entry-1", "fill-a", 0.5, 100.0)
        restored = PaperExecution.from_state(self.engine.to_state())
        self.assertAlmostEqual(restored.position.quantity, 0.5)
        self.assertAlmostEqual(restored.position.average_entry_price, 100.0)
        self.assertEqual(
            restored.apply_fill("entry-1", "fill-a", 0.5, 100.0)["event"],
            "DUPLICATE_FILL_IGNORED",
        )
        restored.apply_fill("entry-1", "fill-b", 1.5, 102.0)
        self.assertAlmostEqual(restored.position.average_entry_price, 101.5)
        self.assertEqual(restored.orders["entry-1"].status, "FILLED")

    def test_execution_state_round_trip_preserves_partial_exit_pnl(self):
        self.engine.submit_entry("entry-1", 2.0, 90.0, 120.0)
        self.engine.apply_fill("entry-1", "entry-fill", 2.0, 100.0)
        self.engine.submit_exit("exit-1", 1.0)
        self.engine.apply_fill("exit-1", "exit-fill", 1.0, 110.0)
        restored = PaperExecution.from_state(self.engine.to_state())
        self.assertAlmostEqual(restored.position.quantity, 1.0)
        self.assertAlmostEqual(restored.realized_pnl, 9.79)
        restored.submit_exit("exit-2")
        restored.apply_fill("exit-2", "exit-fill-2", 1.0, 105.0)
        self.assertIsNone(restored.position)

    def test_execution_state_corruption_fails_closed(self):
        state = self.engine.to_state()
        state["processed_event_ids"] = ["duplicate", "duplicate"]
        with self.assertRaisesRegex(ValueError, "event IDs"):
            PaperExecution.from_state(state)
        state = self.engine.to_state()
        state["fee_rate"] = float("nan")
        with self.assertRaises(ValueError):
            PaperExecution.from_state(state)

    def test_execution_state_rejects_inconsistent_order_status(self):
        self.engine.submit_entry("entry-1", 1.0, 90.0, 120.0)
        state = self.engine.to_state()
        state["orders"]["entry-1"]["status"] = "FILLED"
        with self.assertRaisesRegex(ValueError, "remaining quantity"):
            PaperExecution.from_state(state)


if __name__ == "__main__":
    unittest.main()
