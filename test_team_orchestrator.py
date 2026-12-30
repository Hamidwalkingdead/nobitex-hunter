import unittest

from team_orchestrator import build_team_report


class TeamOrchestratorTests(unittest.TestCase):
    def test_four_roles_are_always_present(self):
        report = build_team_report({
            "proposals": [], "scanner_eligible_count": 0,
            "entry_gate_open": False, "orders_submitted": 0,
            "state_or_ledger_written": False,
        })
        self.assertEqual(set(report["roles"]), {
            "market_hunter", "strategy_analyst", "risk_manager", "execution_operator"
        })

    def test_risk_veto_blocks_execution_plan(self):
        report = build_team_report({
            "proposals": [{
                "market": "BTCIRT", "score": 0.8,
                "expected_net_return": 0.01, "expected_net_profit": 1000,
                "allowed": False, "block_reasons": ["daily_loss_limit"],
            }],
            "scanner_eligible_count": 1, "entry_gate_open": False,
            "orders_submitted": 0, "state_or_ledger_written": False,
        })
        self.assertEqual(report["decision"], "NO_ENTRY")
        self.assertEqual(report["roles"]["execution_operator"]["paper_entry_plan"], [])
        self.assertEqual(report["roles"]["risk_manager"]["rejected"][0]["reasons"], ["daily_loss_limit"])

    def test_live_orders_are_never_enabled(self):
        report = build_team_report({
            "proposals": [], "scanner_eligible_count": 0,
            "entry_gate_open": False,
        })
        execution = report["roles"]["execution_operator"]
        self.assertEqual(execution["orders_submitted"], 0)
        self.assertFalse(execution["live_trading_enabled"])


if __name__ == "__main__":
    unittest.main()
