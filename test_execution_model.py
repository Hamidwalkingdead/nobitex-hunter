import unittest

from execution_model import simulate_market_fill


class ExecutionModelTests(unittest.TestCase):
    def setUp(self):
        self.now_ms = 1_800_000_000_000
        self.book = {
            "last_update": self.now_ms - 1000,
            "bids": [[100, 5], [99, 10]],
            "asks": [[101, 5], [102, 10]],
        }

    def test_buy_fill_uses_ask_depth_and_vwap(self):
        result = simulate_market_fill(
            self.book, "BUY", "btc-rls", quote_notional=1010,
            fee_rate=0.001, max_slippage_rate=0.02, now_ms=self.now_ms,
        )
        self.assertAlmostEqual(result["notional"], 1010)
        expected_quantity = 5 + 505 / 102
        self.assertAlmostEqual(result["quantity"], expected_quantity)
        self.assertAlmostEqual(result["price"], 1010 / expected_quantity)
        self.assertAlmostEqual(result["fee"], 1.01)
        self.assertEqual(result["mode"], "DEPTH_WEIGHTED_PAPER_FILL_ONLY")
        self.assertEqual(result["orders_submitted"], 0)

    def test_sell_fill_uses_bid_depth_and_vwap(self):
        result = simulate_market_fill(
            self.book, "SELL", "btc-rls", quantity=10,
            fee_rate=0.001, max_slippage_rate=0.02, now_ms=self.now_ms,
        )
        self.assertAlmostEqual(result["notional"], 995)
        self.assertAlmostEqual(result["quantity"], 10)
        self.assertAlmostEqual(result["price"], 99.5)
        self.assertAlmostEqual(result["fee"], 0.995)

    def test_buy_rejects_insufficient_ask_depth(self):
        book = dict(self.book, asks=[[101, 1]])
        with self.assertRaisesRegex(ValueError, "insufficient ask depth"):
            simulate_market_fill(book, "BUY", "btc-rls", quote_notional=500,
                                 max_slippage_rate=1, now_ms=self.now_ms)

    def test_sell_rejects_insufficient_bid_depth(self):
        book = dict(self.book, bids=[[100, 1]])
        with self.assertRaisesRegex(ValueError, "insufficient bid depth"):
            simulate_market_fill(book, "SELL", "btc-rls", quantity=5,
                                 max_slippage_rate=1, now_ms=self.now_ms)

    def test_rejects_stale_order_book(self):
        book = dict(self.book, last_update=self.now_ms - 60000)
        with self.assertRaisesRegex(ValueError, "stale"):
            simulate_market_fill(book, "BUY", "btc-rls", quote_notional=100,
                                 now_ms=self.now_ms)

    def test_rejects_crossed_order_book(self):
        book = dict(self.book, bids=[[102, 5]], asks=[[101, 5]])
        with self.assertRaisesRegex(ValueError, "crossed"):
            simulate_market_fill(book, "BUY", "btc-rls", quote_notional=100,
                                 now_ms=self.now_ms)

    def test_rejects_unsorted_depth(self):
        book = dict(self.book, asks=[[102, 5], [101, 10]])
        with self.assertRaisesRegex(ValueError, "not price-sorted"):
            simulate_market_fill(book, "BUY", "btc-rls", quote_notional=100,
                                 now_ms=self.now_ms)

    def test_rejects_slippage_above_limit(self):
        with self.assertRaisesRegex(ValueError, "slippage exceeds"):
            simulate_market_fill(self.book, "BUY", "btc-rls", quote_notional=1010,
                                 max_slippage_rate=0.001, now_ms=self.now_ms)

    def test_rejects_invalid_market_and_side(self):
        with self.assertRaises(ValueError):
            simulate_market_fill(self.book, "HOLD", "btc-rls",
                                 quote_notional=100, now_ms=self.now_ms)
        with self.assertRaises(ValueError):
            simulate_market_fill(self.book, "BUY", "btc-usdt",
                                 quote_notional=100, now_ms=self.now_ms)

    def test_rejects_boolean_fee_and_timestamp(self):
        with self.assertRaisesRegex(ValueError, "boolean"):
            simulate_market_fill(self.book, "BUY", "btc-rls",
                                 quote_notional=100, fee_rate=True,
                                 now_ms=self.now_ms)
        with self.assertRaisesRegex(ValueError, "integer"):
            simulate_market_fill(self.book, "BUY", "btc-rls",
                                 quote_notional=100, now_ms=True)

    def test_rejects_malformed_depth_level(self):
        book = dict(self.book, bids=[[100]])
        with self.assertRaisesRegex(ValueError, "malformed"):
            simulate_market_fill(book, "SELL", "btc-rls", quantity=1,
                                 now_ms=self.now_ms)


if __name__ == "__main__":
    unittest.main()
