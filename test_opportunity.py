import unittest
from opportunity import evaluate_opportunity


class OpportunityTests(unittest.TestCase):
    def setUp(self):
        # Smooth rising closes with enough history for all indicators.
        import math
        self.closes = [100 + i * 0.12 + 0.6 * math.sin(i * 1.5) for i in range(60)]
        self.volumes = [100.0] * 20
        self.volumes[-3:] = [180.0, 190.0, 200.0]
        self.bids = [[99.9, 1000], [99.8, 1000]]
        self.asks = [[100.1, 1000], [100.2, 1000]]

    def test_returns_ranked_opportunity(self):
        result = evaluate_opportunity(
            self.closes, self.volumes, 100.0, 100.1,
            self.bids, self.asks, 10000,
            buy_slippage=0.0001, sell_slippage=0.0001,
            min_net_return=0.001
        )
        self.assertGreaterEqual(result["score"], 65)
        self.assertTrue(result["eligible"])

    def test_wide_spread_rejected(self):
        result = evaluate_opportunity(
            self.closes, self.volumes, 98.0, 100.0,
            self.bids, self.asks, 10000
        )
        self.assertFalse(result["eligible"])
        self.assertIn("spread_too_wide", result["reasons"])

    def test_low_depth_rejected(self):
        result = evaluate_opportunity(
            self.closes, self.volumes, 100.0, 100.1,
            [[99.9, 1]], [[100.1, 1]], 10000
        )
        self.assertFalse(result["eligible"])
        self.assertIn("insufficient_orderbook_depth", result["reasons"])

    def test_requires_history(self):
        with self.assertRaises(ValueError):
            evaluate_opportunity([1, 2, 3], [1] * 20, 10, 10, self.bids, self.asks, 100)


if __name__ == "__main__":
    unittest.main()
