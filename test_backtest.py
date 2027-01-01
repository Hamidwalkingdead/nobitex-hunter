import unittest

from backtest import backtest_market, run_public_market_backtest, _net_trigger_price


def flat_candles(count=80):
    return [{
        "time": 1_800_000_000 + i * 300,
        "open": 100.0, "high": 100.2, "low": 99.8,
        "close": 100.0, "volume": 1000.0,
    } for i in range(count)]


class BacktestTests(unittest.TestCase):
    def test_flat_market_does_not_create_trades(self):
        result = backtest_market(flat_candles())
        self.assertEqual(result["trades"], 0)
        self.assertEqual(result["net_profit"], 0)
        self.assertEqual(result["mode"], "HISTORICAL_OHLCV_BACKTEST_ESTIMATED_COSTS")

    def test_reports_cost_assumptions_and_stop_first_policy(self):
        result = backtest_market(flat_candles())
        self.assertFalse(result["assumptions"]["historical_orderbook_available"])
        self.assertEqual(result["assumptions"]["intrabar_priority"],
                         "stop_loss_before_take_profit")
        self.assertGreater(result["assumptions"]["spread_rate"], 0)
        self.assertGreater(result["assumptions"]["buy_fee"], 0)
        self.assertGreater(result["assumptions"]["sell_fee"], 0)

    def test_rejects_non_finite_candle(self):
        candles = flat_candles()
        candles[10]["close"] = float("nan")
        with self.assertRaises(ValueError):
            backtest_market(candles)

    def test_rejects_duplicate_or_unsorted_timestamps(self):
        candles = flat_candles()
        candles[10]["time"] = candles[9]["time"]
        with self.assertRaises(ValueError):
            backtest_market(candles)

    def test_public_backtest_uses_closed_candle_adapter(self):
        from unittest.mock import patch
        with patch("market_data.fetch_closed_ohlcv", return_value=flat_candles(672)) as fetch:
            result = run_public_market_backtest("btc-rls", days=7, interval_minutes=15)
        fetch.assert_called_once()
        self.assertEqual(result["history_request"]["days"], 7)
        self.assertEqual(result["history_request"]["interval_minutes"], 15)

    def test_public_backtest_rejects_truncated_15m_history(self):
        from unittest.mock import patch
        from backtest import run_public_market_backtest
        with patch("market_data.fetch_closed_ohlcv", return_value=flat_candles(659)):
            with self.assertRaisesRegex(ValueError, "insufficient public candle history"):
                run_public_market_backtest("btc-rls", days=30, interval_minutes=15)

    def test_public_backtest_records_full_history_coverage(self):
        from unittest.mock import patch
        from backtest import run_public_market_backtest
        candles = flat_candles(720)
        with patch("market_data.fetch_closed_ohlcv", return_value=candles), \
             patch("backtest.backtest_market", return_value={"candles": 720}) as replay:
            result = run_public_market_backtest("btc-rls", days=30, interval_minutes=60)
        self.assertEqual(result["history_request"]["minimum_candles"], 576)
        self.assertEqual(result["history_request"]["coverage_ratio"], 1.0)
        replay.assert_called_once()

    def test_public_backtest_rejects_boolean_days_and_interval(self):
        with self.assertRaises(ValueError):
            run_public_market_backtest("btc-rls", days=True)
        with self.assertRaises(ValueError):
            run_public_market_backtest("btc-rls", interval_minutes=True)

    def test_public_backtest_rejects_excessive_history_window(self):
        with self.assertRaises(ValueError):
            run_public_market_backtest("btc-rls", days=366)

    def test_trigger_price_includes_spread_and_slippage_on_both_sides(self):
        from engine_core import round_trip_pnl
        entry = 100.0
        fee_buy, fee_sell = 0.0025, 0.0025
        spread, slip, target = 0.004, 0.0005, 0.012
        trigger = _net_trigger_price(entry, target, fee_buy, fee_sell, spread, slip)
        half = spread / 2.0
        economics = round_trip_pnl(
            10_000.0, entry * (1 + half), trigger * (1 - half),
            fee_buy, fee_sell, slip, slip
        )
        self.assertAlmostEqual(economics["net_return"], target, places=10)

    def test_stop_is_selected_when_stop_and_target_hit_same_candle(self):
        candles = [
            {"time": 1_800_000_000, "open": 100, "high": 101, "low": 99,
             "close": 100, "volume": 1000},
            {"time": 1_800_000_300, "open": 100, "high": 150, "low": 50,
             "close": 100, "volume": 1000},
            {"time": 1_800_000_600, "open": 100, "high": 101, "low": 99,
             "close": 100, "volume": 1000},
        ]
        from unittest.mock import patch
        with patch("backtest._signal", return_value=True):
            result = backtest_market(candles, cooldown_candles=0)
        self.assertEqual(result["trades"], 1)
        self.assertEqual(result["trade_log"][0]["reason"], "stop_loss")
        self.assertLess(result["trade_log"][0]["net_profit"], 0)

    def test_numeric_string_parameters_are_normalized(self):
        result = backtest_market(
            flat_candles(), initial_balance="100000000",
            trade_size="10000000", buy_fee="0.0025",
            sell_fee="0.0025", spread_rate="0.004",
        )
        self.assertEqual(result["trades"], 0)

    def test_rejects_non_finite_parameters(self):
        with self.assertRaises(ValueError):
            backtest_market(flat_candles(), spread_rate=float("nan"))

    def test_rejects_boolean_candle_limits(self):
        with self.assertRaises(ValueError):
            backtest_market(flat_candles(), max_hold_candles=True)

    def test_rejects_trade_size_above_initial_balance(self):
        with self.assertRaises(ValueError):
            backtest_market(flat_candles(), trade_size=200_000_000)



    def test_max_holding_time_exit(self):
        from unittest.mock import patch
        with patch("backtest._signal", return_value=True):
            result = backtest_market(flat_candles(3), max_hold_candles=1,
                                     cooldown_candles=0, stop_net_return=-0.02)
        self.assertEqual(result["trades"], 1)
        self.assertEqual(result["trade_log"][0]["reason"], "max_holding_time")

    def test_open_position_is_closed_at_end_of_data(self):
        from unittest.mock import patch
        with patch("backtest._signal", return_value=True):
            result = backtest_market(flat_candles(2), cooldown_candles=0,
                                     stop_net_return=-0.02)
        self.assertEqual(result["trades"], 1)
        self.assertEqual(result["trade_log"][0]["reason"], "end_of_data")

    def test_take_profit_exit(self):
        from unittest.mock import patch
        candles = flat_candles(3)
        target = _net_trigger_price(100.0, 0.012, 0.0025, 0.0025, 0.004, 0.0005)
        candles[2]["high"] = target * 1.01
        with patch("backtest._signal", return_value=True):
            result = backtest_market(candles, cooldown_candles=0,
                                     stop_net_return=-0.02)
        self.assertEqual(result["trades"], 1)
        self.assertEqual(result["trade_log"][0]["reason"], "take_profit")
        self.assertGreater(result["trade_log"][0]["net_profit"], 0)

    def test_daily_loss_limit_blocks_new_entries_for_that_day(self):
        from unittest.mock import patch
        candles = flat_candles(5)
        stop = _net_trigger_price(100.0, -0.02, 0.0025, 0.0025, 0.004, 0.0005)
        candles[1]["low"] = stop * 0.99
        with patch("backtest._signal", return_value=True):
            result = backtest_market(candles, cooldown_candles=0,
                                     max_daily_loss_ratio=0.00001)
        self.assertEqual(result["trades"], 1)
        self.assertEqual(result["trade_log"][0]["reason"], "stop_loss")

    def test_consecutive_loss_limit_stops_replay(self):
        from unittest.mock import patch
        candles = flat_candles(6)
        stop = _net_trigger_price(100.0, -0.02, 0.0025, 0.0025, 0.004, 0.0005)
        candles[1]["low"] = stop * 0.99
        with patch("backtest._signal", return_value=True):
            result = backtest_market(candles, cooldown_candles=0,
                                     max_consecutive_losses=1)
        self.assertEqual(result["trades"], 1)
        self.assertEqual(result["trade_log"][0]["reason"], "stop_loss")

    def test_drawdown_captures_adverse_intrabar_open_position_value(self):
        from unittest.mock import patch
        candles = flat_candles(3)
        candles[1]["low"] = 99.5
        with patch("backtest._signal", return_value=True):
            result = backtest_market(candles, cooldown_candles=0)
        realized_loss_ratio = abs(result["net_profit"]) / 100_000_000
        self.assertGreater(result["max_drawdown"], realized_loss_ratio)

    def test_breakout_signal_family(self):
        from unittest.mock import patch
        from backtest import _signal
        closes = [100 + i * 0.1 for i in range(60)]
        params = {
            "strategy_type": "breakout", "ema_fast": 10, "ema_slow": 20,
            "rsi_min": 50, "rsi_max": 80, "momentum3_min": 0,
            "momentum6_min": 0, "volume_ratio_min": 1,
            "volatility_min": 0, "volatility_max": 0.1,
            "breakout_lookback": 10, "breakout_buffer": 0,
        }
        with patch("backtest.ema", side_effect=[106, 105]), \
             patch("backtest.rsi_wilder", return_value=60):
            self.assertTrue(_signal(closes, [100] * 60, params))

    def test_mean_reversion_signal_family(self):
        from unittest.mock import patch
        from backtest import _signal
        closes = [100] * 59 + [90]
        params = {
            "strategy_type": "mean_reversion", "ema_fast": 10, "ema_slow": 20,
            "mean_reversion_zscore": 1, "mean_reversion_rsi_max": 30,
            "volume_ratio_min": 1, "volatility_min": 0, "volatility_max": 0.99,
        }
        with patch("backtest.ema", side_effect=[110, 105]), \
             patch("backtest.rsi_wilder", return_value=25):
            self.assertTrue(_signal(closes, [100] * 60, params))

    def test_pullback_signal_family(self):
        from unittest.mock import patch
        from backtest import _signal
        closes = [100 + i * 0.1 for i in range(60)]
        params = {
            "strategy_type": "pullback", "ema_fast": 10, "ema_slow": 20,
            "pullback_rsi_min": 40, "pullback_rsi_max": 60,
            "momentum6_min": 0, "volume_ratio_min": 1,
            "volatility_min": 0, "volatility_max": 0.1,
        }
        with patch("backtest.ema", side_effect=[105.85, 105, 105.85]), \
             patch("backtest.rsi_wilder", return_value=50):
            self.assertTrue(_signal(closes, [100] * 60, params))

    def test_signal_rejects_unknown_strategy_type(self):
        from backtest import normalize_signal_params
        with self.assertRaises(ValueError):
            normalize_signal_params({"strategy_type": "guaranteed_profit"})

    def test_walk_forward_start_index_blocks_training_entries(self):
        from unittest.mock import patch
        candles = flat_candles(5)
        with patch("backtest._signal", return_value=True):
            result = backtest_market(candles, start_index=3,
                                     cooldown_candles=0, stop_net_return=-0.02)
        self.assertEqual(result["trades"], 1)
        self.assertEqual(result["trade_log"][0]["entry_time"], candles[4]["time"])
        self.assertEqual(result["assumptions"]["start_index"], 3)

    def test_walk_forward_start_index_rejects_boolean(self):
        with self.assertRaises(ValueError):
            backtest_market(flat_candles(3), start_index=True)

    def test_signal_parameter_validation(self):
        from backtest import normalize_signal_params
        with self.assertRaises(ValueError):
            normalize_signal_params({"ema_fast": 50, "ema_slow": 20})
        with self.assertRaises(ValueError):
            normalize_signal_params({"volume_average_period": 30, "volume_period": 20})
        with self.assertRaises(ValueError):
            normalize_signal_params({"rsi_min": True})
        with self.assertRaises(ValueError):
            normalize_signal_params({"unknown_parameter": 1})

    def test_drawdown_uses_prior_close_marked_peak(self):
        from unittest.mock import patch
        candles = flat_candles(4)
        candles[1].update({"high": 102.1, "low": 99.8, "close": 102.0})
        candles[2].update({"open": 102.0, "high": 102.1, "low": 100.5, "close": 100.5})
        candles[3].update({"open": 100.5, "high": 100.7, "low": 100.3, "close": 100.5})
        with patch("backtest._signal", return_value=True):
            result = backtest_market(candles, cooldown_candles=0, take_net_return=0.05)
        self.assertGreater(result["max_drawdown"], 0.001)

    def test_drawdown_metric_discloses_intrabar_basis(self):
        result = backtest_market(flat_candles())
        self.assertEqual(
            result["drawdown_basis"],
            "close_marked_peak_to_adverse_intrabar_low_including_open_position_pnl",
        )

if __name__ == "__main__":
    unittest.main()
