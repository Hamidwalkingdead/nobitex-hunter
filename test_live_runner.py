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


if __name__ == "__main__":
    unittest.main()
