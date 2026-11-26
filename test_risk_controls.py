import unittest
from datetime import datetime, timezone, timedelta
from risk_controls import evaluate_entry_risk


class RiskControlTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 11, 26, 12, 0, tzinfo=timezone.utc)
        self.state = {"balance": 50_000_000, "positions": []}

    def test_allows_valid_entry(self):
        result = evaluate_entry_risk(self.state, [], "btc-rls", 10_000_000, now=self.now)
        self.assertTrue(result["allowed"])

    def test_blocks_duplicate_market(self):
        state = {"balance": 50_000_000, "positions": [{"market": "btc-rls", "amount": 10_000_000}]}
        result = evaluate_entry_risk(state, [], "btc-rls", 10_000_000, now=self.now)
        self.assertIn("market_already_open", result["reasons"])

    def test_blocks_excess_exposure(self):
        state = {"balance": 50_000_000, "positions": [{"market": "eth-rls", "amount": 45_000_000}]}
        result = evaluate_entry_risk(state, [], "btc-rls", 10_000_000, now=self.now)
        self.assertIn("max_total_exposure", result["reasons"])

    def test_blocks_daily_loss(self):
        trades = [{"time": "2026-11-26T11:00:00+00:00", "action": "SELL", "market": "eth-rls", "net_profit": -2_000_000}]
        result = evaluate_entry_risk(self.state, trades, "btc-rls", 1_000_000, now=self.now)
        self.assertIn("daily_loss_limit", result["reasons"])

    def test_blocks_consecutive_losses(self):
        trades = [
            {"time": "2026-11-25T11:00:00+00:00", "action": "SELL", "market": "a-rls", "net_profit": -1},
            {"time": "2026-11-25T11:01:00+00:00", "action": "SELL", "market": "b-rls", "net_profit": -1},
            {"time": "2026-11-25T11:02:00+00:00", "action": "SELL", "market": "c-rls", "net_profit": -1},
        ]
        result = evaluate_entry_risk(self.state, trades, "btc-rls", 1_000_000, now=self.now)
        self.assertIn("consecutive_loss_limit", result["reasons"])

    def test_blocks_market_cooldown(self):
        trades = [{"time": "2026-11-26T11:45:00+00:00", "action": "SELL", "market": "btc-rls", "net_profit": -100}]
        result = evaluate_entry_risk(self.state, trades, "btc-rls", 1_000_000, now=self.now)
        self.assertIn("market_cooldown", result["reasons"])

    def test_nan_trade_size_fails_closed(self):
        result = evaluate_entry_risk(self.state, [], "btc-rls", float("nan"), now=self.now)
        self.assertFalse(result["allowed"])
        self.assertIn("invalid_portfolio_or_risk_input", result["reasons"])

    def test_nan_balance_fails_closed(self):
        state = {"balance": float("nan"), "positions": []}
        result = evaluate_entry_risk(state, [], "btc-rls", 1_000_000, now=self.now)
        self.assertFalse(result["allowed"])
        self.assertIn("invalid_portfolio_or_risk_input", result["reasons"])

    def test_non_finite_ledger_profit_fails_closed(self):
        trades = [{"time": "2026-11-26T11:00:00+00:00", "action": "SELL", "market": "eth-rls", "net_profit": "nan"}]
        result = evaluate_entry_risk(self.state, trades, "btc-rls", 1_000_000, now=self.now)
        self.assertFalse(result["allowed"])
        self.assertIn("invalid_trade_ledger", result["reasons"])

    def test_daily_loss_uses_portfolio_timezone(self):
        local_tz = timezone(timedelta(hours=3, minutes=30))
        now = datetime(2026, 11, 26, 1, 0, tzinfo=local_tz)
        # 2026-11-25 22:00 UTC is 2026-11-26 01:30 local.
        trades = [{"time": "2026-11-25T22:00:00+00:00", "action": "SELL", "market": "eth-rls", "net_profit": -2_000_000}]
        result = evaluate_entry_risk(self.state, trades, "btc-rls", 1_000_000, now=now)
        self.assertIn("daily_loss_limit", result["reasons"])


if __name__ == "__main__":
    unittest.main()
