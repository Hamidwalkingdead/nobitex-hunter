import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import walk_forward_research


def _candles(count):
    base = 1_800_000_000
    return [
        {"time": base + i * 3600, "open": 100, "high": 101,
         "low": 99, "close": 100, "volume": 100}
        for i in range(count)
    ]


def _metrics(candles, *, profit=1000, trades=6, factor=1.2):
    return {
        "candles": len(candles), "trades": trades, "win_rate": 0.6,
        "net_profit": profit, "max_drawdown": 0.01,
        "profit_factor": factor, "ending_balance": 100001000,
    }


class WalkForwardResearchTests(unittest.TestCase):
    def test_walk_forward_uses_chronological_holdout_start_index(self):
        candles = _candles(120 * 24)
        def fake_backtest(rows, **kwargs):
            return _metrics(rows, profit=1000)
        with patch.object(walk_forward_research, "fetch_closed_ohlcv", return_value=candles), \
             patch.object(walk_forward_research, "backtest_market", side_effect=fake_backtest) as replay:
            result = walk_forward_research.run_walk_forward(markets=("btc-rls",))
        self.assertEqual(result["successful_markets"], 1)
        self.assertEqual(result["robust_holdout_passes"], 8)
        self.assertEqual(result["decision"], "RESEARCH_ONLY_NO_GO")
        self.assertEqual(result["markets"]["btc-rls"]["strategies"]["baseline"]["holdout"]["candles"], 721)
        self.assertEqual(replay.call_count, 16)
        holdout_calls = [call for call in replay.call_args_list if "start_index" in call.kwargs]
        self.assertEqual(len(holdout_calls), 8)
        self.assertTrue(all(call.kwargs["start_index"] > 0 for call in holdout_calls))

    def test_walk_forward_rejects_variants_that_fail_holdout(self):
        candles = _candles(120 * 24)
        def fake_backtest(rows, **kwargs):
            if "start_index" in kwargs:
                return _metrics(rows, profit=-1000, factor=0.5)
            return _metrics(rows, profit=5000)
        with patch.object(walk_forward_research, "fetch_closed_ohlcv", return_value=candles), \
             patch.object(walk_forward_research, "backtest_market", side_effect=fake_backtest):
            result = walk_forward_research.run_walk_forward(markets=("btc-rls",))
        self.assertEqual(result["robust_holdout_passes"], 0)
        self.assertEqual(result["decision"], "RESEARCH_ONLY_NO_GO")

    def test_no_loss_profit_factor_is_allowed_only_with_positive_holdout(self):
        candles = _candles(120 * 24)
        def fake_backtest(rows, **kwargs):
            return _metrics(rows, profit=100, factor=None)
        with patch.object(walk_forward_research, "fetch_closed_ohlcv", return_value=candles), \
             patch.object(walk_forward_research, "backtest_market", side_effect=fake_backtest):
            result = walk_forward_research.run_walk_forward(markets=("btc-rls",))
        self.assertEqual(result["robust_holdout_passes"], 8)

    def test_insufficient_history_is_reported_not_used(self):
        with patch.object(walk_forward_research, "fetch_closed_ohlcv", return_value=_candles(20)):
            result = walk_forward_research.run_walk_forward(markets=("btc-rls",))
        self.assertFalse(result["markets"]["btc-rls"]["ok"])
        self.assertIn("insufficient candle history", result["markets"]["btc-rls"]["error"])

    def test_walk_forward_rejects_truncated_history(self):
        with patch.object(walk_forward_research, "fetch_closed_ohlcv", return_value=_candles(1000)):
            result = walk_forward_research.run_walk_forward(markets=("btc-rls",))
        self.assertFalse(result["markets"]["btc-rls"]["ok"])
        self.assertIn("insufficient candle history", result["markets"]["btc-rls"]["error"])

    def test_walk_forward_report_is_written(self):
        candles = _candles(120 * 24)
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "walk_forward.json"
            with patch.object(walk_forward_research, "fetch_closed_ohlcv", return_value=candles), \
                 patch.object(walk_forward_research, "backtest_market", side_effect=lambda rows, **kw: _metrics(rows)):
                result = walk_forward_research.run_walk_forward(
                    markets=("btc-rls",), output_path=path,
                )
            stored = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(stored["successful_markets"], 1)
            self.assertEqual(result["decision"], "RESEARCH_ONLY_NO_GO")

    def test_strategy_requires_confirmation_across_three_markets(self):
        candles = _candles(120 * 24)
        with patch.object(walk_forward_research, "fetch_closed_ohlcv", return_value=candles), \
             patch.object(walk_forward_research, "backtest_market", side_effect=lambda rows, **kw: _metrics(rows)):
            result = walk_forward_research.run_walk_forward(
                markets=("btc-rls", "eth-rls", "xrp-rls"),
            )
        self.assertEqual(result["robust_strategy_passes"], 8)
        self.assertEqual(result["decision"], "REQUIRES_REVIEW")

    def test_walk_forward_validates_ranges_and_market_list(self):
        with self.assertRaises(ValueError):
            walk_forward_research.run_walk_forward(days=30)
        with self.assertRaises(ValueError):
            walk_forward_research.run_walk_forward(holdout_days=10)
        with self.assertRaises(ValueError):
            walk_forward_research.run_walk_forward(markets=("btc-rls", "btc-rls"))
        with self.assertRaises(ValueError):
            walk_forward_research.run_walk_forward(interval_minutes=5)


if __name__ == "__main__":
    unittest.main()
