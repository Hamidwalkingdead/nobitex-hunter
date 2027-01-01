import unittest
from unittest.mock import patch
import scanner


def breakout_candles():
    import math
    rows = []
    closes = [100 + i * .12 + .6 * math.sin(i * 1.5) for i in range(60)]
    for i, close in enumerate(closes):
        rows.append({
            "time": 1_800_000_000 + i * 300,
            "open": close - 0.05,
            "high": close + 0.10,
            "low": close - 0.10,
            "close": close,
            "volume": 100,
        })
    prior_high = max(row["high"] for row in rows[-21:-1])
    last_open = rows[-2]["close"]
    last_close = prior_high + 1.0
    rows[-1].update({
        "open": last_open,
        "high": last_close + 0.1,
        "low": last_open - 0.1,
        "close": last_close,
        "volume": 250,
    })
    return rows


class ScannerTests(unittest.TestCase):
    def test_scan_ranks_candidates_and_keeps_all_market_prices(self):
        markets = {
            "btc-rls": {"market": "btc-rls", "bid": 100, "ask": 100.1, "spread": 0.001, "volume_dst": 1000, "is_closed": False},
            "eth-rls": {"market": "eth-rls", "bid": 200, "ask": 200.1, "spread": 0.0005, "volume_dst": 2000, "is_closed": False},
            "low-rls": {"market": "low-rls", "bid": 10, "ask": 10.1, "spread": 0.01, "volume_dst": 3000, "is_closed": False},
        }
        candles = breakout_candles()
        candles[-3]["volume"] = 180
        candles[-2]["volume"] = 190
        candles[-1]["volume"] = 200
        book = {"bids": [["100", "10000"], ["99.9", "10000"]],
                "asks": [["100.1", "10000"], ["100.2", "10000"]],
                "last_update": 1}
        with patch.object(scanner.time, "time", return_value=1_800_018_001), \
             patch.object(scanner, "fetch_all_stats", return_value=markets), \
             patch.object(scanner, "fetch_all_orderbooks", return_value={}), \
             patch.object(scanner, "fetch_orderbook", return_value=book), \
             patch.object(scanner, "fetch_closed_ohlcv", return_value=candles):
            result = scanner.scan_once(trade_notional=10000, top_n=5, min_net_return=0.001,
                                       buy_slippage=0.0001, sell_slippage=0.0001)
        self.assertEqual(result["market_count"], 3)
        self.assertEqual(result["candidate_count"], 2)
        self.assertEqual(set(result["prices"]), set(markets))
        self.assertEqual(len(result["ranked"]), 2)
        self.assertEqual(result["mode"], "READ_ONLY_PAPER_SCAN")
        self.assertEqual(result["fallback_markets"], ["eth-rls", "btc-rls"])
        self.assertTrue(all(x["orderbook_source"] == "single_market_fallback" for x in result["ranked"]))

    def test_bulk_orderbook_is_used_without_fallback(self):
        markets = {"btc-rls": {"market": "btc-rls", "bid": 100, "ask": 100.1,
                               "spread": .001, "volume_dst": 1000, "is_closed": False}}
        book = {"bids": [["100", "10000"]], "asks": [["100.1", "10000"]], "last_update": 1}
        candles = breakout_candles()
        with patch.object(scanner.time, "time", return_value=1_800_018_001), \
             patch.object(scanner, "fetch_all_stats", return_value=markets), \
             patch.object(scanner, "fetch_all_orderbooks", return_value={"btc-rls": book}), \
             patch.object(scanner, "fetch_orderbook") as fallback, \
             patch.object(scanner, "fetch_closed_ohlcv", return_value=candles):
            result = scanner.scan_once(trade_notional=10000)
        fallback.assert_not_called()
        self.assertEqual(result["ranked"][0]["orderbook_source"], "bulk_all")
        self.assertEqual(result["fallback_markets"], [])

    def test_stale_candles_are_rejected_before_scoring(self):
        markets = {"btc-rls": {"market": "btc-rls", "bid": 100, "ask": 100.1,
                               "spread": .001, "volume_dst": 1000, "is_closed": False}}
        candles = [{"time": 1_800_000_000 + i * 300,
                    "close": 100 + i * .12, "volume": 100} for i in range(60)]
        book = {"bids": [["100", "10000"]], "asks": [["100.1", "10000"]],
                "last_update": 1}
        with patch.object(scanner.time, "time", return_value=1_800_100_000), \
             patch.object(scanner, "fetch_all_stats", return_value=markets), \
             patch.object(scanner, "fetch_all_orderbooks", return_value={"btc-rls": book}), \
             patch.object(scanner, "fetch_closed_ohlcv", return_value=candles):
            result = scanner.scan_once()
        self.assertEqual(result["ranked"], [])
        self.assertEqual(len(result["errors"]), 1)
        self.assertIn("stale or future candle history", result["errors"][0]["error"])

    def test_market_failure_is_reported_not_silenced(self):
        markets = {"btc-rls": {"market": "btc-rls", "bid": 100, "ask": 100.1,
                              "spread": .001, "volume_dst": 1000, "is_closed": False}}
        with patch.object(scanner, "fetch_all_stats", return_value=markets), \
             patch.object(scanner, "fetch_all_orderbooks", return_value={}), \
             patch.object(scanner, "fetch_orderbook", side_effect=RuntimeError("book offline")):
            result = scanner.scan_once()
        self.assertEqual(len(result["errors"]), 1)
        self.assertIn("book offline", result["errors"][0]["error"])
        self.assertEqual(result["ranked"], [])
        self.assertEqual(result["fallback_markets"], ["btc-rls"])


if __name__ == "__main__":
    unittest.main()
