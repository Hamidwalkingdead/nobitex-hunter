import unittest
from market_data import normalize_stats, select_candidates, symbol_for_market


class MarketDataTests(unittest.TestCase):
    def setUp(self):
        self.payload = {
            "status": "ok",
            "stats": {
                "btc-rls": {"bestBuy": "99", "bestSell": "100", "volumeDst": "1000", "isClosed": False},
                "eth-rls": {"bestBuy": "98", "bestSell": "100", "volumeDst": "2000", "isClosed": False},
                "bad-rls": {"bestBuy": "0", "bestSell": "0", "volumeDst": "500"},
                "usdt-usdt": {"bestBuy": "1", "bestSell": "1", "volumeDst": "9000"},
                "closed-rls": {"bestBuy": "99", "bestSell": "100", "volumeDst": "5000", "isClosed": True}
            }
        }

    def test_normalize_only_valid_rls_markets(self):
        rows = normalize_stats(self.payload)
        self.assertEqual(set(rows), {"btc-rls", "eth-rls", "closed-rls"})
        self.assertAlmostEqual(rows["btc-rls"]["spread"], 0.01)

    def test_candidates_rank_by_volume_and_exclude_closed(self):
        rows = normalize_stats(self.payload)
        picked = select_candidates(rows, limit=5, max_spread=0.03)
        self.assertEqual([x["market"] for x in picked], ["eth-rls", "btc-rls"])

    def test_candidates_apply_spread(self):
        rows = normalize_stats(self.payload)
        picked = select_candidates(rows, max_spread=0.005)
        self.assertEqual(picked, [])

    def test_symbol_mapping(self):
        self.assertEqual(symbol_for_market("btc-rls"), "BTCIRT")

    def test_reject_non_rls(self):
        with self.assertRaises(ValueError):
            symbol_for_market("btc-usdt")

    def test_fetch_closed_ohlcv_filters_unfinished_and_keeps_volume(self):
        from unittest.mock import patch
        from market_data import fetch_closed_ohlcv
        payload = {
            "s": "ok",
            "t": [100, 400, 700],
            "o": [10, 11, 12],
            "h": [11, 12, 13],
            "l": [9, 10, 11],
            "c": [10.5, 11.5, 12.5],
            "v": [100, 200, 300],
        }
        with patch("market_data._get_json", return_value=payload):
            rows = fetch_closed_ohlcv("btc-rls", interval_minutes=5, now=850)
        self.assertEqual([row["close"] for row in rows], [10.5, 11.5])
        self.assertEqual([row["volume"] for row in rows], [100, 200])

    def test_fetch_closed_ohlcv_rejects_mismatched_arrays(self):
        from unittest.mock import patch
        from market_data import fetch_closed_ohlcv
        payload = {"s": "ok", "t": [100], "o": [10], "h": [11],
                   "l": [9], "c": [10], "v": []}
        with patch("market_data._get_json", return_value=payload):
            with self.assertRaises(ValueError):
                fetch_closed_ohlcv("btc-rls", now=1000)


if __name__ == "__main__":
    unittest.main()
