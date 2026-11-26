import csv
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from paper_cycle import run_cycle


class PaperCycleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.state_path = os.path.join(self.temp.name, "state.json")
        self.trades_path = os.path.join(self.temp.name, "trades.csv")
        with open(self.state_path, "w", encoding="utf-8") as handle:
            json.dump({"balance": 100_000_000, "positions": []}, handle)
        with open(self.trades_path, "w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=["time", "action", "market", "net_profit"])
            writer.writeheader()

    def tearDown(self):
        self.temp.cleanup()

    def _mock_scan(self):
        return {
            "ranked": [{
                "market": "btc-rls", "eligible": True, "score": 90,
                "expected_net_return": 0.004, "expected_net_profit": 40_000,
            }],
            "eligible_count": 1, "errors": [],
        }

    def test_pending_exit_blocks_all_new_proposals(self):
        monitor = {
            "open_position_count": 1, "entry_allowed": False,
            "exit_markets": ["eth-rls"],
            "entry_block_reasons": ["pending_position_exits"],
            "quote_errors": [],
        }
        with patch("paper_cycle.monitor_state", return_value=monitor):
            with patch("paper_cycle.scan_once", return_value=self._mock_scan()):
                result = run_cycle(self.state_path, self.trades_path)
        self.assertFalse(result["proposals"][0]["allowed"])
        self.assertIn("pending_position_exits", result["proposals"][0]["block_reasons"])
        self.assertEqual(result["orders_submitted"], 0)
        self.assertFalse(result["state_or_ledger_written"])

    def test_valid_scan_candidate_passes_when_all_gates_open(self):
        monitor = {
            "open_position_count": 0, "entry_allowed": True,
            "exit_markets": [], "entry_block_reasons": [],
            "quote_errors": [],
        }
        with patch("paper_cycle.monitor_state", return_value=monitor):
            with patch("paper_cycle.scan_once", return_value=self._mock_scan()):
                result = run_cycle(self.state_path, self.trades_path)
        self.assertTrue(result["proposals"][0]["allowed"])
        self.assertEqual(result["proposals"][0]["market"], "btc-rls")

    def test_timezone_aware_loss_enforces_market_cooldown(self):
        recent = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
        with open(self.trades_path, "w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=["time", "action", "market", "net_profit"])
            writer.writeheader()
            writer.writerow({"time": recent, "action": "SELL", "market": "btc-rls", "net_profit": -100})
        monitor = {
            "open_position_count": 0, "entry_allowed": True,
            "exit_markets": [], "entry_block_reasons": [],
            "quote_errors": [],
        }
        with patch("paper_cycle.monitor_state", return_value=monitor):
            with patch("paper_cycle.scan_once", return_value=self._mock_scan()):
                result = run_cycle(self.state_path, self.trades_path)
        self.assertFalse(result["proposals"][0]["allowed"])
        self.assertIn("market_cooldown", result["proposals"][0]["block_reasons"])

    def test_monitor_failure_fails_closed_before_scanning(self):
        with patch("paper_cycle.monitor_state", side_effect=RuntimeError("quote service unavailable")):
            with patch("paper_cycle.scan_once") as scan:
                result = run_cycle(self.state_path, self.trades_path)
        self.assertFalse(result["entry_gate_open"])
        self.assertEqual(result["proposals"], [])
        self.assertEqual(result["fatal_gate_error"], "position_monitor_failed")
        self.assertEqual(result["orders_submitted"], 0)
        self.assertFalse(result["state_or_ledger_written"])
        scan.assert_not_called()

    def test_scanner_failure_returns_no_proposals(self):
        monitor = {
            "open_position_count": 0, "entry_allowed": True,
            "exit_markets": [], "entry_block_reasons": [], "quote_errors": [],
        }
        with patch("paper_cycle.monitor_state", return_value=monitor):
            with patch("paper_cycle.scan_once", side_effect=RuntimeError("API unavailable")):
                result = run_cycle(self.state_path, self.trades_path)
        self.assertFalse(result["entry_gate_open"])
        self.assertEqual(result["proposals"], [])
        self.assertEqual(result["fatal_gate_error"], "market_scanner_failed")
        self.assertEqual(result["orders_submitted"], 0)

    def test_risk_evaluation_failure_blocks_candidate(self):
        monitor = {
            "open_position_count": 0, "entry_allowed": True,
            "exit_markets": [], "entry_block_reasons": [], "quote_errors": [],
        }
        with patch("paper_cycle.monitor_state", return_value=monitor):
            with patch("paper_cycle.scan_once", return_value=self._mock_scan()):
                with patch("paper_cycle.evaluate_entry_risk", side_effect=RuntimeError("bad ledger")):
                    result = run_cycle(self.state_path, self.trades_path)
        self.assertFalse(result["proposals"][0]["allowed"])
        self.assertIn("risk_evaluation_failed", result["proposals"][0]["block_reasons"])
        self.assertEqual(result["orders_submitted"], 0)

    def test_invalid_trade_size_rejected_before_network_calls(self):
        with patch("paper_cycle.monitor_state") as monitor:
            with self.assertRaises(ValueError):
                run_cycle(self.state_path, self.trades_path, trade_size=0)
        monitor.assert_not_called()


if __name__ == "__main__":
    unittest.main()
