import csv
import json
import os
import tempfile
import unittest
from decimal import Decimal
from audit_state import audit_files


class AuditStateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = os.path.join(self.tmp.name, "state.json")
        self.trades = os.path.join(self.tmp.name, "trades.csv")
        with open(self.state, "w", encoding="utf-8") as f:
            json.dump({"balance": 80, "profit": -10, "positions": [{"market": "btc-rls", "amount": 30}]}, f)
        with open(self.trades, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=["market", "action", "net_profit"])
            w.writeheader()
            w.writerow({"market": "eth-rls", "action": "BUY", "net_profit": "0"})
            w.writerow({"market": "eth-rls", "action": "SELL", "net_profit": "-10"})

    def tearDown(self):
        self.tmp.cleanup()

    def test_consistent_ledger_and_equity(self):
        result = audit_files(self.state, self.trades, Decimal("120"))
        self.assertTrue(result["ledger_matches_state"])
        self.assertTrue(result["equity_matches_state"])

    def test_detects_ledger_difference(self):
        result = audit_files(self.state, self.trades, Decimal("120"))
        self.assertEqual(result["ledger_difference"], "0")
        with open(self.state, "w", encoding="utf-8") as f:
            json.dump({"balance": 80, "profit": -9, "positions": [{"market": "btc-rls", "amount": 30}]}, f)
        result = audit_files(self.state, self.trades, Decimal("120"))
        self.assertFalse(result["ledger_matches_state"])

    def test_detects_duplicate_positions(self):
        with open(self.state, "w", encoding="utf-8") as f:
            json.dump({"balance": 50, "profit": 0, "positions": [
                {"market": "btc-rls", "amount": 30},
                {"market": "btc-rls", "amount": 20}]}, f)
        result = audit_files(self.state, self.trades, Decimal("100"))
        self.assertEqual(result["duplicate_markets"], ["btc-rls"])

    def test_accepts_expected_csv_rounding(self):
        with open(self.state, "w", encoding="utf-8") as f:
            json.dump({"balance": 79.65, "profit": -10.35,
                       "positions": [{"market": "btc-rls", "amount": 30}]}, f)
        result = audit_files(self.state, self.trades, Decimal("120"))
        self.assertTrue(result["ledger_matches_state"])
        self.assertAlmostEqual(float(result["ledger_difference"]), -0.35)


if __name__ == "__main__":
    unittest.main()
