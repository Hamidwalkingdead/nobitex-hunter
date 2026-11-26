import unittest
from engine_core import (
    ema, rsi_wilder, closed_candles, round_trip_pnl,
    spread_fraction, book_notional, net_exit_price
)


class EngineCoreTests(unittest.TestCase):
    def test_ema_constant(self):
        self.assertAlmostEqual(ema([10] * 60, 20), 10)

    def test_ema_requires_history(self):
        with self.assertRaises(ValueError):
            ema([1, 2], 3)

    def test_rsi_all_up(self):
        self.assertEqual(rsi_wilder(list(range(1, 20)), 14), 100)

    def test_rsi_all_down(self):
        self.assertEqual(rsi_wilder(list(range(20, 1, -1)), 14), 0)

    def test_closed_candle_drops_in_progress(self):
        result = closed_candles([100, 400, 700], [10, 11, 12], 300, now=850)
        self.assertEqual(result, [10, 11])

    def test_closed_candles_checks_lengths(self):
        with self.assertRaises(ValueError):
            closed_candles([1, 2], [10], 300, now=1000)

    def test_round_trip_accounts_for_both_fees(self):
        result = round_trip_pnl(1_000_000, 100, 101, 0.0025, 0.0025)
        self.assertLess(result["net_profit"], 5_000)
        self.assertGreater(result["net_profit"], 0)

    def test_round_trip_loss_after_costs(self):
        result = round_trip_pnl(1_000_000, 100, 100, 0.0025, 0.0025)
        self.assertLess(result["net_profit"], 0)

    def test_spread(self):
        self.assertAlmostEqual(spread_fraction(99, 100), 0.01)

    def test_invalid_spread(self):
        with self.assertRaises(ValueError):
            spread_fraction(101, 100)

    def test_book_notional(self):
        levels = [["100", "2"], ["105", "3"], ["0", "4"]]
        self.assertAlmostEqual(book_notional(levels, max_price=102), 200)

    def test_net_exit_price_reaches_target(self):
        target = net_exit_price(100, 0.01, 0.0025, 0.0025)
        result = round_trip_pnl(1_000_000, 100, target, 0.0025, 0.0025)
        self.assertAlmostEqual(result["net_return"], 0.01, places=9)

    def test_round_trip_rejects_nan_and_infinity(self):
        for bad in (float("nan"), float("inf"), float("-inf")):
            with self.subTest(value=bad):
                with self.assertRaises(ValueError):
                    round_trip_pnl(1_000_000, 100, bad, 0.0025, 0.0025)

    def test_round_trip_rejects_fee_rate_at_or_above_one(self):
        with self.assertRaises(ValueError):
            round_trip_pnl(1_000_000, 100, 101, 1.0, 0.0025)

    def test_exit_price_rejects_non_finite_inputs(self):
        with self.assertRaises(ValueError):
            net_exit_price(100, float("nan"), 0.0025, 0.0025)

    def test_exit_price_rejects_invalid_fee_rates(self):
        with self.assertRaises(ValueError):
            net_exit_price(100, 0.01, 0.0025, 1.0)


if __name__ == "__main__":
    unittest.main()
