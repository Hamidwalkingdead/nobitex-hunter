import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import paper_engine
from paper_ledger import commit_event, read_paper_events


class PaperEngineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.events = root / "events.jsonl"
        self.snapshot = root / "state.json"
        self.now_ms = int(time.time() * 1000)
        self.book = {
            "last_update": self.now_ms - 500,
            "bids": [[100, 100]],
            "asks": [[100.1, 100]],
        }
        self.scan = {
            "market_count": 1, "candidate_count": 1, "eligible_count": 1,
            "errors": [],
            "ranked": [{
                "market": "btc-rls", "eligible": True, "score": 80,
                "expected_net_return": 0.01, "signal_candle_time": 1_800_000_000,
            }],
        }

    def tearDown(self):
        self.temp.cleanup()

    def run_cycle(self, **kwargs):
        with patch.object(paper_engine, "fetch_all_orderbooks", return_value={"btc-rls": self.book}), \
             patch.object(paper_engine, "scan_once", return_value=self.scan), \
             patch.object(paper_engine, "evaluate_entry_risk", return_value={"allowed": True, "reasons": []}):
            return paper_engine.run_paper_engine_cycle(
                self.events, self.snapshot, initial_balance=2000,
                trade_size=1000, **kwargs,
            )

    def seed_position(self, price=100, fee=2.5):
        return commit_event({
            "event_id": "seed-buy",
            "time": datetime.now().astimezone().isoformat(),
            "action": "BUY", "market": "btc-rls",
            "price": price, "quantity": 10, "fee": fee,
        }, self.events, self.snapshot, 2000)

    def test_one_cycle_records_depth_based_buy_without_real_order(self):
        result = self.run_cycle()
        self.assertEqual(result["mode"], "PAPER_ONLY_ONE_SHOT_CYCLE")
        self.assertEqual(result["orders_submitted"], 0)
        self.assertEqual(result["open_position_count"], 1)
        self.assertEqual(result["ledger_event_count"], 1)
        self.assertEqual(len(result["entry_fills"]), 1)
        self.assertGreater(result["entry_fills"][0]["actual_expected_net_return"], 0.002)
        position = __import__("paper_ledger").rebuild_state(
            2000, read_paper_events(self.events)
        )["positions"]["btc-rls"]
        self.assertAlmostEqual(position["take_net_return"],
                               result["entry_fills"][0]["actual_expected_net_return"])
        self.assertAlmostEqual(result["cash_balance"], 997.5)
        self.assertEqual(len(read_paper_events(self.events)), 1)

    def test_replayed_signal_after_closed_trade_is_not_reported_as_new_fill(self):
        buy_time = datetime.now().astimezone().isoformat()
        commit_event({
            "event_id": "BUY:btc-rls:1800000000",
            "time": buy_time, "action": "BUY", "market": "btc-rls",
            "price": 100, "quantity": 1, "fee": 0.25,
        }, self.events, self.snapshot, 2000)
        commit_event({
            "event_id": "seed-sell",
            "time": buy_time, "action": "SELL", "market": "btc-rls",
            "price": 110, "quantity": 1, "fee": 0.275,
        }, self.events, self.snapshot, 2000)
        result = self.run_cycle()
        self.assertEqual(result["entry_fills"], [])
        self.assertEqual(result["open_position_count"], 0)
        self.assertEqual(result["ledger_event_count"], 2)
        self.assertIn("duplicate_signal_event", result["entry_rejections"][0]["reasons"])

    def test_existing_position_is_sold_when_net_stop_is_hit(self):
        self.seed_position()
        self.book = {
            "last_update": int(time.time() * 1000) - 500,
            "bids": [[97, 100]], "asks": [[97.2, 100]],
        }
        self.scan = {"market_count": 0, "candidate_count": 0,
                     "eligible_count": 0, "errors": [], "ranked": []}
        result = self.run_cycle()
        self.assertEqual(result["open_position_count"], 0)
        self.assertEqual(result["ledger_event_count"], 2)
        self.assertEqual(result["exit_decisions"][0]["reason"], "net_stop_loss")
        self.assertEqual(result["exit_fills"][0]["reason"], "net_stop_loss")
        self.assertEqual(result["orders_submitted"], 0)

    def test_stale_open_position_quote_blocks_new_entries(self):
        self.seed_position()
        self.book = dict(self.book, last_update=int(time.time() * 1000) - 60000)
        result = self.run_cycle()
        self.assertEqual(result["entry_fills"], [])
        self.assertEqual(result["open_position_count"], 1)
        self.assertTrue(result["entry_rejections"])
        self.assertIn("open_position_quote_or_exit_unavailable", result["entry_rejections"][0]["reasons"])
        self.assertEqual(result["errors"][0]["stage"], "position_monitor")

    def test_actual_depth_cost_can_cancel_an_apparently_eligible_entry(self):
        self.book = {
            "last_update": int(time.time() * 1000) - 500,
            "bids": [[100, 100]],
            "asks": [[100.1, 1], [103, 100]],
        }
        result = self.run_cycle(max_slippage_rate=0.05)
        self.assertEqual(result["entry_fills"], [])
        self.assertEqual(result["ledger_event_count"], 0)
        self.assertIn("actual depth-weighted entry leaves insufficient net edge",
                      result["entry_rejections"][0]["error"])

    def test_risk_gate_can_reject_candidate_without_ledger_write(self):
        with patch.object(paper_engine, "fetch_all_orderbooks", return_value={"btc-rls": self.book}), \
             patch.object(paper_engine, "scan_once", return_value=self.scan), \
             patch.object(paper_engine, "evaluate_entry_risk", return_value={"allowed": False, "reasons": ["daily_loss_limit"]}):
            result = paper_engine.run_paper_engine_cycle(
                self.events, self.snapshot, initial_balance=2000, trade_size=1000,
            )
        self.assertEqual(result["entry_fills"], [])
        self.assertEqual(result["entry_rejections"][0]["reasons"], ["daily_loss_limit"])
        self.assertEqual(result["ledger_event_count"], 0)

    def test_scanner_failure_does_not_submit_orders(self):
        with patch.object(paper_engine, "fetch_all_orderbooks", return_value={}), \
             patch.object(paper_engine, "scan_once", side_effect=RuntimeError("scanner offline")):
            result = paper_engine.run_paper_engine_cycle(
                self.events, self.snapshot, initial_balance=2000, trade_size=1000,
            )
        self.assertEqual(result["fatal_error"], "market_scanner_failed")
        self.assertEqual(result["orders_submitted"], 0)
        self.assertFalse(self.events.exists())

    def test_invalid_slippage_limit_is_rejected_before_network(self):
        with patch.object(paper_engine, "fetch_all_orderbooks") as fetch:
            with self.assertRaises(ValueError):
                paper_engine.run_paper_engine_cycle(
                    self.events, self.snapshot, initial_balance=2000,
                    trade_size=1000, max_slippage_rate=1.0,
                )
        fetch.assert_not_called()


if __name__ == "__main__":
    unittest.main()
