import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import public_backtest_batch


class PublicBacktestBatchTests(unittest.TestCase):
    def test_batch_collects_success_and_market_errors(self):
        def fake(market, **kwargs):
            if market == "bad-rls":
                raise RuntimeError("public history unavailable")
            return {
                "candles": 700, "trades": 3, "win_rate": 2 / 3,
                "net_profit": 1200, "max_drawdown": 0.02,
                "profit_factor": 1.5, "ending_balance": 100001200,
                "assumptions": {"historical_orderbook_available": False},
            }
        with patch.object(public_backtest_batch, "run_public_market_backtest", side_effect=fake):
            result = public_backtest_batch.run_batch(
                markets=("btc-rls", "bad-rls"), days=30, interval_minutes=60,
            )
        self.assertEqual(result["successful_markets"], 1)
        self.assertTrue(result["markets"]["btc-rls"]["ok"])
        self.assertFalse(result["markets"]["bad-rls"]["ok"])
        self.assertIn("public history unavailable", result["markets"]["bad-rls"]["error"])

    def test_batch_writes_json_report_atomically(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "report.json"
            with patch.object(public_backtest_batch, "run_public_market_backtest", return_value={
                "candles": 100, "trades": 0, "win_rate": 0.0, "net_profit": 0.0,
                "max_drawdown": 0.0, "profit_factor": None, "ending_balance": 100000000,
                "assumptions": {},
            }):
                result = public_backtest_batch.run_batch(
                    markets=("btc-rls",), days=1, output_path=path,
                )
            stored = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(result["successful_markets"], 1)
            self.assertEqual(stored["markets"]["btc-rls"]["candles"], 100)
            self.assertFalse(path.with_suffix(".json.tmp").exists())

    def test_batch_marks_truncated_history_unusable(self):
        with patch.object(public_backtest_batch, "run_public_market_backtest", return_value={
            "candles": 659, "trades": 3, "win_rate": 0.0, "net_profit": -1000,
            "max_drawdown": 0.01, "profit_factor": 0.0, "ending_balance": 99999000,
            "assumptions": {},
        }):
            result = public_backtest_batch.run_batch(
                markets=("btc-rls",), days=30, interval_minutes=15,
            )
        market = result["markets"]["btc-rls"]
        self.assertFalse(market["ok"])
        self.assertEqual(market["candles"], 659)
        self.assertIn("truncated OHLCV history", market["error"])
        self.assertEqual(result["successful_markets"], 0)

    def test_batch_rejects_invalid_ranges(self):
        with self.assertRaises(ValueError):
            public_backtest_batch.run_batch(days=True)
        with self.assertRaises(ValueError):
            public_backtest_batch.run_batch(interval_minutes=7)
        with self.assertRaises(ValueError):
            public_backtest_batch.run_batch(trade_size=float("nan"))

    def test_batch_requires_unique_nonempty_market_list(self):
        with self.assertRaises(ValueError):
            public_backtest_batch.run_batch(markets=())
        with self.assertRaises(ValueError):
            public_backtest_batch.run_batch(markets=("btc-rls", "btc-rls"))


if __name__ == "__main__":
    unittest.main()
