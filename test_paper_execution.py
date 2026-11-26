import tempfile
import unittest
from pathlib import Path

from paper_execution import record_paper_fill
from paper_ledger import _read_events


class PaperExecutionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.events = root / "events.jsonl"
        self.snapshot = root / "state.json"
        self.now_ms = 1_800_000_000_000
        self.buy_book = {
            "last_update": self.now_ms - 1000,
            "bids": [[99, 100]],
            "asks": [[100, 100]],
        }
        self.sell_book = {
            "last_update": self.now_ms - 1000,
            "bids": [[110, 100]],
            "asks": [[111, 100]],
        }

    def tearDown(self):
        self.temp.cleanup()

    def record(self, book, action, event_id, **kwargs):
        return record_paper_fill(
            book, action, "btc-rls",
            event_id=event_id,
            event_time="2026-11-26T08:30:00+03:30",
            events_path=self.events,
            snapshot_path=self.snapshot,
            initial_balance=2000,
            now_ms=self.now_ms,
            **kwargs,
        )

    def test_buy_and_sell_fills_flow_through_ledger(self):
        buy = self.record(self.buy_book, "BUY", "buy-1", quote_notional=1000)
        self.assertEqual(buy["mode"], "PAPER_FILL_RECORDED")
        self.assertEqual(buy["orders_submitted"], 0)
        self.assertTrue(buy["new_event_appended"])
        self.assertAlmostEqual(buy["state"]["cash_balance"], 997.5)
        sell = self.record(self.sell_book, "SELL", "sell-1", quantity=10)
        self.assertAlmostEqual(sell["state"]["cash_balance"], 2094.75)
        self.assertAlmostEqual(sell["state"]["realized_pnl"], 94.75)
        self.assertEqual(sell["state"]["positions"], {})

    def test_duplicate_fill_event_is_not_applied_twice(self):
        first = self.record(self.buy_book, "BUY", "buy-unique", quote_notional=1000)
        second = self.record(self.buy_book, "BUY", "buy-unique", quote_notional=1000)
        self.assertFalse(first["duplicate_event"])
        self.assertTrue(second["duplicate_event"])
        self.assertFalse(second["new_event_appended"])
        self.assertEqual(second["state"]["event_count"], 1)
        self.assertEqual(len(_read_events(self.events)), 1)

    def test_insufficient_book_depth_does_not_write_ledger(self):
        book = dict(self.buy_book, asks=[[100, 1]])
        with self.assertRaisesRegex(ValueError, "insufficient ask depth"):
            self.record(book, "BUY", "buy-short-depth", quote_notional=1000)
        self.assertEqual(_read_events(self.events), [])
        self.assertFalse(self.snapshot.exists())

    def test_sell_without_position_does_not_write_ledger(self):
        with self.assertRaisesRegex(ValueError, "without an open"):
            self.record(self.sell_book, "SELL", "sell-empty", quantity=1)
        self.assertEqual(_read_events(self.events), [])

    def test_stale_order_book_does_not_write_ledger(self):
        stale = dict(self.buy_book, last_update=self.now_ms - 60000)
        with self.assertRaisesRegex(ValueError, "stale"):
            self.record(stale, "BUY", "buy-stale", quote_notional=100)
        self.assertEqual(_read_events(self.events), [])


if __name__ == "__main__":
    unittest.main()
