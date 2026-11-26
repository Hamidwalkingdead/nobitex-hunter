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

    def test_fetch_closed_ohlcv_paginates_more_than_400_candles(self):
        from unittest.mock import patch
        from market_data import fetch_closed_ohlcv
        now = 2_000_040
        def payload_for(path, params):
            stamps = list(range(params["from"], params["to"], 60))
            return {
                "s": "ok", "t": stamps,
                "o": [100] * len(stamps), "h": [101] * len(stamps),
                "l": [99] * len(stamps), "c": [100] * len(stamps),
                "v": [10] * len(stamps),
            }
        with patch("market_data._get_json", side_effect=payload_for) as request:
            rows = fetch_closed_ohlcv("btc-rls", interval_minutes=1,
                                      lookback_seconds=500 * 60, now=now)
        self.assertEqual(len(rows), 500)
        self.assertEqual(request.call_count, 2)
        self.assertEqual(rows[0]["time"], now - 500 * 60)
        self.assertEqual(rows[-1]["time"] + 60, now)

    def test_fetch_closed_ohlcv_continues_after_no_data_page(self):
        from unittest.mock import patch
        from market_data import fetch_closed_ohlcv
        now = 2_000_040
        calls = {"count": 0}
        def payload_for(path, params):
            calls["count"] += 1
            if calls["count"] == 1:
                return {"s": "no_data"}
            stamps = list(range(params["from"], params["to"], 60))
            return {
                "s": "ok", "t": stamps,
                "o": [100] * len(stamps), "h": [101] * len(stamps),
                "l": [99] * len(stamps), "c": [100] * len(stamps),
                "v": [10] * len(stamps),
            }
        with patch("market_data._get_json", side_effect=payload_for):
            rows = fetch_closed_ohlcv("btc-rls", interval_minutes=1,
                                      lookback_seconds=500 * 60, now=now)
        self.assertEqual(len(rows), 100)

    def test_fetch_closed_ohlcv_rejects_boolean_interval(self):
        from market_data import fetch_closed_ohlcv
        with self.assertRaises(ValueError):
            fetch_closed_ohlcv("btc-rls", interval_minutes=True)

    def test_fetch_closed_ohlcv_rejects_non_finite_lookback(self):
        from market_data import fetch_closed_ohlcv
        with self.assertRaises(ValueError):
            fetch_closed_ohlcv("btc-rls", lookback_seconds=float("inf"))

    def test_fetch_closed_ohlcv_rejects_mismatched_arrays(self):
        from unittest.mock import patch
        from market_data import fetch_closed_ohlcv
        payload = {"s": "ok", "t": [100], "o": [10], "h": [11],
                   "l": [9], "c": [10], "v": []}
        with patch("market_data._get_json", return_value=payload):
            with self.assertRaises(ValueError):
                fetch_closed_ohlcv("btc-rls", now=1000)

    def test_fetch_closed_ohlcv_rejects_nan_volume(self):
        from unittest.mock import patch
        from market_data import fetch_closed_ohlcv
        payload = {"s": "ok", "t": [100], "o": [10], "h": [11],
                   "l": [9], "c": [10], "v": [float("nan")]}
        with patch("market_data._get_json", return_value=payload):
            with self.assertRaises(ValueError):
                fetch_closed_ohlcv("btc-rls", now=1000)

    def test_fetch_closed_ohlcv_rejects_infinite_price(self):
        from unittest.mock import patch
        from market_data import fetch_closed_ohlcv
        payload = {"s": "ok", "t": [100], "o": [10], "h": [11],
                   "l": [9], "c": [float("inf")], "v": [100]}
        with patch("market_data._get_json", return_value=payload):
            with self.assertRaises(ValueError):
                fetch_closed_ohlcv("btc-rls", now=1000)

    def test_position_quotes_cover_positions_outside_scan_top_n(self):
        from unittest.mock import patch
        from market_data import fetch_position_quotes
        now = 1_800_000_000_000
        positions = [{"market": "btc-rls"}, {"market": "eth-rls"}]
        books = {
            "btc-rls": {"bids": [["100", "2"]], "asks": [["101", "3"]], "last_update": now - 1000}
        }
        fallback_book = {"bids": [["200", "2"]], "asks": [["201", "3"]], "last_update": now - 2000}
        with patch("market_data.fetch_all_orderbooks", return_value=books):
            with patch("market_data.fetch_orderbook", return_value=fallback_book) as fallback:
                result = fetch_position_quotes(positions, now_ms=now)
        fallback.assert_called_once_with("eth-rls", max_age_seconds=30, now_ms=now)
        self.assertEqual(set(result["quotes"]), {"btc-rls", "eth-rls"})
        self.assertEqual(result["quotes"]["btc-rls"]["source"], "bulk_all")
        self.assertEqual(result["quotes"]["eth-rls"]["source"], "single_market_fallback")

    def test_position_quote_errors_are_reported_and_missing_quote_stays_missing(self):
        from unittest.mock import patch
        from market_data import fetch_position_quotes
        now = 1_800_000_000_000
        with patch("market_data.fetch_all_orderbooks", return_value={}):
            with patch("market_data.fetch_orderbook", side_effect=RuntimeError("offline")):
                result = fetch_position_quotes([{"market": "x-rls"}], now_ms=now)
        self.assertEqual(result["quotes"], {})
        self.assertEqual(result["errors"][0]["market"], "x-rls")
        self.assertIn("offline", result["errors"][0]["error"])

    def test_position_quotes_reject_stale_book(self):
        from unittest.mock import patch
        from market_data import fetch_position_quotes
        now = 1_800_000_000_000
        stale = {"bids": [["100", "2"]], "asks": [["101", "3"]], "last_update": now - 60000}
        with patch("market_data.fetch_all_orderbooks", return_value={"btc-rls": stale}):
            result = fetch_position_quotes([{"market": "btc-rls"}], now_ms=now)
        self.assertNotIn("btc-rls", result["quotes"])
        self.assertEqual(result["errors"][0]["market"], "btc-rls")


if __name__ == "__main__":
    unittest.main()
