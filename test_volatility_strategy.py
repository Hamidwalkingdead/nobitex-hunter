import unittest
from volatility_strategy import evaluate_volatility_breakout


def sample_candles(breakout=True):
    rows = []
    for i in range(30):
        rows.append({
            "open": 100.0, "high": 100.2, "low": 99.8,
            "close": 100.0, "volume": 100.0,
        })
    if breakout:
        rows[-1] = {
            "open": 100.0, "high": 102.5, "low": 99.9,
            "close": 102.2, "volume": 250.0,
        }
    return rows


class VolatilityStrategyTests(unittest.TestCase):
    def test_confirms_range_breakout_with_atr_and_volume_expansion(self):
        result = evaluate_volatility_breakout(sample_candles())
        self.assertTrue(result["eligible"], result["reasons"])
        self.assertGreater(result["atr_expansion"], 1.10)
        self.assertGreaterEqual(result["volume_ratio"], 1.35)
        self.assertEqual(result["strategy"], "5m_confirmed_volatility_breakout")

    def test_rejects_market_without_confirmed_breakout(self):
        result = evaluate_volatility_breakout(sample_candles(False))
        self.assertFalse(result["eligible"])
        self.assertIn("no_confirmed_range_breakout", result["reasons"])

    def test_rejects_insufficient_history(self):
        with self.assertRaises(ValueError):
            evaluate_volatility_breakout(sample_candles()[:10])


if __name__ == "__main__":
    unittest.main()
