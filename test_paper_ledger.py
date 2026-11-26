import json
import tempfile
import unittest
from pathlib import Path

from paper_ledger import commit_event, reconcile_ledger, rebuild_state, _read_events


class PaperLedgerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.events = self.root / "paper_events.jsonl"
        self.snapshot = self.root / "paper_state.json"
        self.initial = 1000.0

    def tearDown(self):
        self.temp.cleanup()

    def event(self, event_id, action, price, quantity, fee, market="btc-rls"):
        return {
            "event_id": event_id,
            "time": "2026-11-26T05:30:00+00:00",
            "action": action,
            "market": market,
            "price": price,
            "quantity": quantity,
            "fee": fee,
        }

    def test_buy_sell_round_trip_reconciles_cash_and_realized_pnl(self):
        buy = commit_event(self.event("buy-1", "BUY", 100, 2, 1),
                           self.events, self.snapshot, self.initial)
        self.assertAlmostEqual(buy["state"]["cash_balance"], 799.0)
        self.assertEqual(buy["state"]["open_position_count"] if "open_position_count" in buy["state"] else len(buy["state"]["positions"]), 1)

        sell = commit_event(self.event("sell-1", "SELL", 110, 2, 2),
                            self.events, self.snapshot, self.initial)
        self.assertAlmostEqual(sell["state"]["cash_balance"], 1017.0)
        self.assertAlmostEqual(sell["state"]["realized_pnl"], 17.0)
        self.assertEqual(sell["state"]["positions"], {})
        self.assertEqual(sell["state"]["event_count"], 2)
        self.assertAlmostEqual(_read_events(self.events)[1]["realized_pnl"], 17.0)

    def test_buy_persists_validated_position_exit_thresholds(self):
        event = self.event("buy-targets", "BUY", 100, 1, 0.5)
        event["metadata"] = {"take_net_return": 0.006, "stop_net_return": -0.02}
        result = commit_event(event, self.events, self.snapshot, self.initial)
        position = result["state"]["positions"]["btc-rls"]
        self.assertAlmostEqual(position["take_net_return"], 0.006)
        self.assertAlmostEqual(position["stop_net_return"], -0.02)

    def test_invalid_position_exit_thresholds_are_rejected(self):
        event = self.event("buy-bad-target", "BUY", 100, 1, 0.5)
        event["metadata"] = {"take_net_return": 0, "stop_net_return": -0.02}
        with self.assertRaisesRegex(ValueError, "take_net_return"):
            commit_event(event, self.events, self.snapshot, self.initial)

    def test_duplicate_event_id_is_idempotent(self):
        event = self.event("buy-unique", "BUY", 100, 1, 0.5)
        first = commit_event(event, self.events, self.snapshot, self.initial)
        second = commit_event(event, self.events, self.snapshot, self.initial)
        self.assertFalse(first["duplicate"])
        self.assertTrue(second["duplicate"])
        self.assertEqual(second["state"]["event_count"], 1)
        self.assertEqual(len(_read_events(self.events)), 1)

    def test_retry_repairs_snapshot_after_journal_commit(self):
        from unittest.mock import patch
        event = self.event("buy-retry", "BUY", 100, 1, 0.5)
        with patch("paper_ledger._write_snapshot_atomic", side_effect=OSError("simulated snapshot failure")):
            with self.assertRaises(OSError):
                commit_event(event, self.events, self.snapshot, self.initial)
        self.assertEqual(len(_read_events(self.events)), 1)
        retry = commit_event(event, self.events, self.snapshot, self.initial)
        self.assertTrue(retry["duplicate"])
        self.assertEqual(retry["state"]["event_count"], 1)
        self.assertTrue(self.snapshot.exists())

    def test_insufficient_cash_does_not_append_event(self):
        with self.assertRaises(ValueError):
            commit_event(self.event("buy-large", "BUY", 100, 20, 1),
                         self.events, self.snapshot, self.initial)
        self.assertEqual(_read_events(self.events), [])
        self.assertFalse(self.snapshot.exists())

    def test_duplicate_open_market_is_rejected(self):
        commit_event(self.event("buy-1", "BUY", 100, 1, 0.5),
                     self.events, self.snapshot, self.initial)
        with self.assertRaisesRegex(ValueError, "already has an open"):
            commit_event(self.event("buy-2", "BUY", 101, 1, 0.5),
                         self.events, self.snapshot, self.initial)
        self.assertEqual(len(_read_events(self.events)), 1)

    def test_sell_without_open_position_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "without an open"):
            commit_event(self.event("sell-1", "SELL", 110, 1, 0.5),
                         self.events, self.snapshot, self.initial)

    def test_partial_sell_allocates_entry_cost_and_keeps_remainder(self):
        commit_event(self.event("buy-1", "BUY", 100, 2, 2),
                     self.events, self.snapshot, self.initial)
        result = commit_event(self.event("sell-part", "SELL", 110, 1, 1),
                              self.events, self.snapshot, self.initial)
        self.assertAlmostEqual(result["state"]["realized_pnl"], 8.0)
        position = result["state"]["positions"]["btc-rls"]
        self.assertAlmostEqual(position["quantity"], 1.0)
        self.assertAlmostEqual(position["entry_notional"], 100.0)
        self.assertAlmostEqual(position["entry_fee"], 1.0)

    def test_reconcile_rebuilds_missing_or_corrupt_snapshot(self):
        commit_event(self.event("buy-1", "BUY", 100, 1, 0.5),
                     self.events, self.snapshot, self.initial)
        self.snapshot.write_text("{broken", encoding="utf-8")
        result = reconcile_ledger(self.events, self.snapshot, self.initial)
        restored = json.loads(self.snapshot.read_text(encoding="utf-8"))
        self.assertTrue(result["snapshot_rebuilt"])
        self.assertEqual(result["event_count"], 1)
        self.assertAlmostEqual(restored["cash_balance"], 899.5)

    def test_initial_balance_cannot_change_after_journal_starts(self):
        commit_event(self.event("buy-1", "BUY", 100, 1, 0.5),
                     self.events, self.snapshot, self.initial)
        with self.assertRaisesRegex(ValueError, "initial balance"):
            commit_event(self.event("buy-2", "BUY", 100, 1, 0.5),
                         self.events, self.snapshot, 2000.0)
        self.assertEqual(len(_read_events(self.events)), 1)

    def test_missing_authoritative_journal_does_not_reset_snapshot(self):
        commit_event(self.event("buy-1", "BUY", 100, 1, 0.5),
                     self.events, self.snapshot, self.initial)
        self.events.unlink()
        with self.assertRaisesRegex(ValueError, "snapshot indicates prior events"):
            reconcile_ledger(self.events, self.snapshot, self.initial)

    def test_empty_journal_and_corrupt_snapshot_fail_closed(self):
        self.events.write_text("", encoding="utf-8")
        self.snapshot.write_text("{broken", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "unreadable snapshot"):
            reconcile_ledger(self.events, self.snapshot, self.initial)

    def test_unterminated_journal_record_fails_closed(self):
        self.events.write_text('{"seq":1}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "unterminated"):
            _read_events(self.events)

    def test_invalid_journal_sequence_fails_closed(self):
        self.events.write_text(json.dumps({
            "seq": 2, "event_id": "bad", "action": "BUY",
            "market": "btc-rls", "time": "2026-11-26T05:30:00+00:00",
            "price": 100, "quantity": 1, "fee": 0.5,
        }) + "\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "sequence mismatch"):
            _read_events(self.events)

    def test_event_requires_timezone_aware_timestamp(self):
        event = self.event("buy-naive", "BUY", 100, 1, 0.5)
        event["time"] = "2026-11-26T05:30:00"
        with self.assertRaisesRegex(ValueError, "timezone"):
            commit_event(event, self.events, self.snapshot, self.initial)

    def test_legacy_user_state_and_trade_paths_are_protected(self):
        from paper_ledger import validate_ledger_paths
        legacy_state = Path.home() / "nobitex_hunter" / "state.json"
        legacy_trades = Path.home() / "nobitex_hunter" / "trades.csv"
        with self.assertRaisesRegex(ValueError, "legacy user paper files are protected"):
            validate_ledger_paths(self.events, legacy_state)
        with self.assertRaisesRegex(ValueError, "legacy user paper files are protected"):
            validate_ledger_paths(self.events, legacy_trades)

    def test_event_and_snapshot_must_be_separate_jsonl_and_json_files(self):
        from paper_ledger import validate_ledger_paths
        with self.assertRaisesRegex(ValueError, "different files"):
            validate_ledger_paths(self.events, self.events)
        with self.assertRaisesRegex(ValueError, "requires separate"):
            validate_ledger_paths(self.root / "events.csv", self.snapshot)

    def test_boolean_financial_values_are_rejected(self):
        event = self.event("buy-bool", "BUY", True, 1, 0.5)
        with self.assertRaisesRegex(ValueError, "boolean"):
            commit_event(event, self.events, self.snapshot, self.initial)

    def test_fee_must_be_smaller_than_fill_notional(self):
        with self.assertRaisesRegex(ValueError, "fee must be smaller"):
            commit_event(self.event("buy-fee", "BUY", 100, 1, 100),
                         self.events, self.snapshot, self.initial)

    def test_non_rls_market_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "RLS spot pair"):
            commit_event(self.event("buy-usdt", "BUY", 100, 1, 0.5, "btc-usdt"),
                         self.events, self.snapshot, self.initial)


if __name__ == "__main__":
    unittest.main()
