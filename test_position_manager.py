import unittest

from position_manager import evaluate_positions


class PositionManagerTests(unittest.TestCase):
    def setUp(self):
        self.now_ms = 1_800_000_000_000
        self.position = {
            "market": "btc-rls", "entry": 100.0,
            "amount": 1_000_000.0, "opened": self.now_ms / 1000 - 60,
        }
        self.prices = {
            "btc-rls": {
                "bid": 100.8, "ask": 101.0,
                "last_update": self.now_ms - 1000,
            }
        }

    def test_missing_quote_halts_new_entries(self):
        result = evaluate_positions([self.position], {}, self.now_ms)
        self.assertFalse(result["entry_allowed"])
        self.assertEqual(result["positions"][0]["reason"], "missing_quote")

    def test_stale_quote_halts_new_entries(self):
        prices = {"btc-rls": dict(self.prices["btc-rls"], last_update=self.now_ms - 60000)}
        result = evaluate_positions([self.position], prices, self.now_ms)
        self.assertFalse(result["entry_allowed"])
        self.assertEqual(result["positions"][0]["reason"], "stale_or_invalid_quote")

    def test_fresh_profitable_quote_holds_until_net_target(self):
        result = evaluate_positions([self.position], self.prices, self.now_ms)
        self.assertTrue(result["entry_allowed"])
        self.assertEqual(result["positions"][0]["action"], "HOLD")
        self.assertGreater(result["positions"][0]["net_profit"], 0)

    def test_net_take_profit_triggers_exit(self):
        prices = {"btc-rls": dict(self.prices["btc-rls"], bid=104.0, ask=104.2)}
        result = evaluate_positions([self.position], prices, self.now_ms)
        self.assertEqual(result["positions"][0]["reason"], "net_take_profit")

    def test_flat_quote_does_not_trigger_stop_from_costs_alone(self):
        prices = {"btc-rls": dict(self.prices["btc-rls"], bid=100.0, ask=100.2)}
        result = evaluate_positions([self.position], prices, self.now_ms)
        self.assertEqual(result["positions"][0]["action"], "HOLD")
        self.assertEqual(result["positions"][0]["reason"], "hold")
        self.assertLess(result["positions"][0]["net_return"], 0)

    def test_net_stop_loss_triggers_exit(self):
        prices = {"btc-rls": dict(self.prices["btc-rls"], bid=98.0, ask=98.2)}
        result = evaluate_positions([self.position], prices, self.now_ms)
        self.assertEqual(result["positions"][0]["reason"], "net_stop_loss")

    def test_max_hold_triggers_exit(self):
        position = dict(self.position, opened=self.now_ms / 1000 - 20000)
        result = evaluate_positions([position], self.prices, self.now_ms, max_hold_seconds=10000)
        self.assertEqual(result["positions"][0]["reason"], "max_holding_time")

    def test_one_stale_market_blocks_entries_but_fresh_position_is_evaluated(self):
        second = dict(self.position, market="eth-rls")
        result = evaluate_positions([self.position, second], self.prices, self.now_ms)
        self.assertFalse(result["entry_allowed"])
        self.assertEqual(result["positions"][0]["action"], "HOLD")
        self.assertEqual(result["positions"][1]["reason"], "missing_quote")

    def test_pending_exit_blocks_new_entries(self):
        prices = {"btc-rls": dict(self.prices["btc-rls"], bid=98.0, ask=98.2)}
        result = evaluate_positions([self.position], prices, self.now_ms)
        self.assertEqual(result["positions"][0]["action"], "EXIT")
        self.assertEqual(result["exit_markets"], ["btc-rls"])
        self.assertFalse(result["entry_allowed"])
        self.assertIn("pending_position_exits", result["entry_block_reasons"])

    def test_quote_age_never_reports_negative_clock_skew(self):
        prices = {"btc-rls": dict(self.prices["btc-rls"], last_update=self.now_ms + 1000)}
        result = evaluate_positions([self.position], prices, self.now_ms)
        self.assertEqual(result["positions"][0]["quote_age_seconds"], 0.0)

    def test_invalid_thresholds_rejected(self):
        with self.assertRaises(ValueError):
            evaluate_positions([self.position], self.prices, self.now_ms, stop_net_return=0.01)


if __name__ == "__main__":
    unittest.main()
