import unittest

from ai_desk import (
    MODE, chief_agent, crawler_agent, evaluate_candidate,
    fills_agent, run_desk, size_agent, social_agent, vet_agent,
)


GOOD = {
    "market": "btc-rls", "eligible": True, "score": 85,
    "rsi": 58, "spread": 0.001, "expected_net_return": 0.004,
    "momentum_3": 0.002, "ask": 1000, "bid": 999,
}
STATE = {"balance": 100_000_000, "positions": []}


class AIDeskTests(unittest.TestCase):
    def test_all_eight_roles_are_reported(self):
        result = evaluate_candidate(GOOD, STATE, [], 10_000_000)
        self.assertEqual(len(result["agents"]), 8)
        self.assertEqual(result["mode"], MODE)
        self.assertEqual(result["orders_submitted"], 0)

    def test_paper_plan_only_when_mandatory_gates_pass(self):
        result = evaluate_candidate(GOOD, STATE, [], 10_000_000)
        self.assertEqual(result["decision"], "PAPER_PLAN")
        self.assertFalse(result["paper_order"] is None)
        self.assertFalse(result["agents"][-2]["submitted_to_exchange"])

    def test_scanner_rejection_blocks(self):
        candidate = dict(GOOD, eligible=False)
        result = evaluate_candidate(candidate, STATE, [], 10_000_000)
        self.assertEqual(result["decision"], "NO_TRADE")

    def test_bad_technical_confirmation_blocks(self):
        candidate = dict(GOOD, rsi=80)
        result = evaluate_candidate(candidate, STATE, [], 10_000_000)
        self.assertEqual(result["decision"], "NO_TRADE")

    def test_risk_gate_blocks_duplicate_market(self):
        state = dict(STATE, positions=[{"market": "btc-rls", "amount": 1}])
        result = evaluate_candidate(GOOD, state, [], 10_000_000)
        self.assertEqual(result["decision"], "NO_TRADE")
        self.assertIn("market_already_open", result["agents"][5]["reasons"])

    def test_risk_gate_blocks_insufficient_balance(self):
        state = dict(STATE, balance=1_000, positions=[])
        result = evaluate_candidate(GOOD, state, [], 10_000_000)
        self.assertEqual(result["decision"], "NO_TRADE")

    def test_news_and_social_are_never_invented(self):
        self.assertEqual(crawler_agent()["status"], "unavailable")
        self.assertEqual(social_agent()["status"], "unavailable")
        result = evaluate_candidate(GOOD, STATE, [], 10_000_000)
        self.assertEqual(result["agents"][2]["sentiment"], None)
        self.assertEqual(result["agents"][3]["sentiment"], None)

    def test_valid_external_context_is_labeled(self):
        self.assertEqual(crawler_agent({"sentiment": "negative"})["status"], "observed")
        self.assertEqual(social_agent({"sentiment": "positive"})["status"], "observed")

    def test_size_agent_rejects_bad_values(self):
        with self.assertRaises(ValueError):
            size_agent(GOOD, 0)
        with self.assertRaises(ValueError):
            size_agent(dict(GOOD, ask=float("nan")), 1000)

    def test_sizing_rejects_stop_loss_above_risk_budget(self):
        with self.assertRaisesRegex(ValueError, "exceeds the configured risk budget"):
            size_agent(GOOD, 1000, stop_fraction=0.02, max_loss_fraction=0.005)

    def test_invalid_sizing_blocks_even_when_risk_gate_is_open(self):
        result = evaluate_candidate(dict(GOOD, ask=float("nan")),
                                    STATE, [], 10_000_000)
        self.assertEqual(result["decision"], "NO_TRADE")
        self.assertEqual(result["agents"][6]["reason"], "sizing_failed")

    def test_fills_agent_never_submits(self):
        sizing = size_agent(GOOD, 1000)
        blocked = fills_agent("btc-rls", sizing, {"allowed": False})
        self.assertEqual(blocked["status"], "blocked")
        allowed = fills_agent("btc-rls", sizing, {"allowed": True})
        self.assertFalse(allowed["submitted_to_exchange"])

    def test_run_desk_returns_audit_summary(self):
        result = run_desk({"market_count": 1, "ranked": [GOOD]},
                          STATE, [], 10_000_000)
        self.assertEqual(result["candidate_count"], 1)
        self.assertEqual(result["paper_plans"], 1)
        self.assertFalse(result["state_or_ledger_written"])

    def test_missing_market_is_rejected(self):
        with self.assertRaises(ValueError):
            evaluate_candidate(dict(GOOD, market=" "), STATE, [], 10_000_000)


if __name__ == "__main__":
    unittest.main()
