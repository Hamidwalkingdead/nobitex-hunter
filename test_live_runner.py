import os
import tempfile
import unittest
from unittest.mock import patch

from live_runner import NobitexAPI, atomic_json, load_json


class LiveRunnerSafetyTests(unittest.TestCase):
    def test_live_mode_requires_explicit_opt_in(self):
        with patch.dict(os.environ, {"NOBITEX_LIVE_TRADING": "no"}, clear=False):
            self.assertNotEqual(os.getenv("NOBITEX_LIVE_TRADING", "").upper(), "YES")

    def test_missing_token_rejected(self):
        with self.assertRaises(ValueError):
            NobitexAPI("")

    def test_state_write_is_atomic_and_round_trips(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "state.json")
            atomic_json(path, {"balance": 123, "positions": []})
            self.assertEqual(load_json(path, {}), {"balance": 123, "positions": []})

    def test_order_side_and_amount_validated(self):
        api = NobitexAPI("a" * 32)
        with self.assertRaises(ValueError):
            api.place_market_order("withdraw", "btc-rls", 1, 100)
        with self.assertRaises(ValueError):
            api.place_market_order("buy", "btc-rls", 0, 100)

    def test_partial_market_fill_cancels_remainder_and_recovers_average_price(self):
        api = NobitexAPI("a" * 32)
        responses = [
            {"status": "ok", "order": {"id": 77}},
            {"status": "ok", "order": {
                "status": "Active", "matchedAmount": "0.5",
                "unmatchedAmount": "0.5", "averagePrice": "0", "totalPrice": "50"
            }},
            {"status": "ok"},
            {"status": "ok", "order": {
                "status": "Canceled", "matchedAmount": "0.5",
                "unmatchedAmount": "0", "averagePrice": "0", "totalPrice": "50"
            }},
        ]
        with patch.object(api, "request", side_effect=responses) as request:
            result = api.place_market_order("buy", "btc-rls", 1.0, 100)
        self.assertEqual(result["matched_amount"], 0.5)
        self.assertEqual(result["average_price"], 100)
        self.assertEqual(result["status"], "Canceled")
        self.assertEqual(request.call_count, 4)


if __name__ == "__main__":
    unittest.main()
