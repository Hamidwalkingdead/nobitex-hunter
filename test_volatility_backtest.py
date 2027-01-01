import unittest
from unittest.mock import patch

from volatility_backtest import backtest_volatility_market, run_public_volatility_backtest


def flat_candles(count=80):
    return [{
        "time": 1_800_000_000 + i * 300,
        "open": 100.0, "high": 100.2, "low": 99.8,
        "close": 100.0, "volume": 1000.0,
    } for i in range(count)]


class VolatilityBacktestTests(unittest.TestCase):
    def test_flat_market_has_no_trades(self):
        report = backtest_volatility_market(flat_candles())
        self.assertEqual(report["trades"], 0)
        self.assertEqual(report["net_profit"], 0)
        self.assertIn("same evaluate_volatility_breakout",
                      report["assumptions"]["signal"])

    def test_signal_enters_at_next_candle_open(self):
        candles = flat_candles(35)
        candles[30].update({
            "open": 100.0, "high": 102.5, "low": 99.9,
            "close": 102.2, "volume": 2500.0,
        })
        candles[31].update({
            "open": 102.2, "high": 105.0, "low": 102.0,
            "close": 104.0, "volume": 1000.0,
        })
        with patch("volatility_backtest.evaluate_volatility_breakout",
                   side_effect=lambda history: {
                       "eligible": len(history) == 31, "score": 95
                   }):
            report = backtest_volatility_market(candles, cooldown_candles=0)
        self.assertGreaterEqual(report["trades"], 1)
        self.assertEqual(report["trade_log"][0]["entry_time"], candles[31]["time"])
        self.assertEqual(report["trade_log"][0]["entry_price"], candles[31]["open"])

    def test_stop_has_priority_if_both_stop_and_target_hit(self):
        candles = flat_candles(4)
        candles[1].update({"open": 100.0, "high": 150.0, "low": 50.0, "close": 100.0})
        with patch("volatility_backtest.evaluate_volatility_breakout",
                   return_value={"eligible": True, "score": 90}):
            report = backtest_volatility_market(candles, cooldown_candles=0)
        self.assertEqual(report["trade_log"][0]["reason"], "stop_loss")
        self.assertLess(report["trade_log"][0]["net_profit"], 0)

    def test_rejects_invalid_risk_settings(self):
        with self.assertRaises(ValueError):
            backtest_volatility_market(flat_candles(), stop_net_return=0.1)
        with self.assertRaises(ValueError):
            backtest_volatility_market(flat_candles(), trade_size=60_000_000)

    def test_public_backtest_checks_history_coverage(self):
        candles = flat_candles(672)
        with patch("market_data.fetch_closed_ohlcv", return_value=candles) as fetch:
            report = run_public_volatility_backtest("btc-rls", days=7, interval_minutes=15)
        fetch.assert_called_once()
        self.assertEqual(report["history_request"]["coverage_ratio"], 1.0)

    def test_public_backtest_rejects_truncated_history(self):
        with patch("market_data.fetch_closed_ohlcv", return_value=flat_candles(100)):
            with self.assertRaisesRegex(ValueError, "insufficient public candle history"):
                run_public_volatility_backtest("btc-rls", days=7, interval_minutes=15)


if __name__ == "__main__":
    unittest.main()
