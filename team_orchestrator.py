"""Four-role trading desk for Nobitex Hunter.

Each role has a strict boundary. The current implementation is deliberately
read-only: the execution role emits an execution plan but never submits orders.
"""
from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timezone

from paper_cycle import run_cycle


ROLE_NAMES = {
    "market_hunter": "شکارچی بازار",
    "strategy_analyst": "استراتژیست",
    "risk_manager": "مدیر ریسک",
    "execution_operator": "مسئول اجرا",
}


def build_team_report(cycle: dict) -> dict:
    proposals = cycle.get("proposals") or []
    allowed = [p for p in proposals if p.get("allowed")]
    blocked = [p for p in proposals if not p.get("allowed")]

    hunter = {
        "role": ROLE_NAMES["market_hunter"],
        "status": "completed" if not cycle.get("scan_errors") else "partial",
        "eligible_count": cycle.get("scanner_eligible_count", 0),
        "opportunities": [
            {
                "market": p.get("market"),
                "score": p.get("score"),
                "expected_net_return": p.get("expected_net_return"),
                "expected_net_profit": p.get("expected_net_profit"),
            }
            for p in proposals
        ],
        "scan_errors": cycle.get("scan_errors", []),
    }
    strategist = {
        "role": ROLE_NAMES["strategy_analyst"],
        "status": "completed",
        "method": "scanner evidence: closed candles, RSI, momentum, volume, volatility, spread, order-book depth and estimated fees/slippage",
        "candidate_count": len(proposals),
        "ranked_markets": [p.get("market") for p in sorted(
            proposals, key=lambda p: (p.get("score") or 0), reverse=True
        )],
        "rule": "No candidate is promoted without positive estimated net return after modeled fees and slippage.",
    }
    risk = {
        "role": ROLE_NAMES["risk_manager"],
        "status": "completed" if not cycle.get("fatal_gate_error") else "blocked",
        "portfolio_entry_gate_open": bool(cycle.get("entry_gate_open")),
        "approved_for_paper_plan": [p.get("market") for p in allowed],
        "rejected": [
            {"market": p.get("market"), "reasons": p.get("block_reasons", [])}
            for p in blocked
        ],
        "pending_exit_markets": cycle.get("pending_exit_markets", []),
        "monitor_errors": cycle.get("monitor_quote_errors", []),
        "fatal_gate_error": cycle.get("fatal_gate_error"),
        "veto_policy": "Any missing, stale, inconsistent or failed risk/monitor input blocks entry.",
    }
    execution = {
        "role": ROLE_NAMES["execution_operator"],
        "status": "plan_only",
        "mode": cycle.get("mode", "READ_ONLY_PAPER_CYCLE"),
        "paper_entry_plan": [p.get("market") for p in allowed],
        "orders_submitted": 0,
        "state_or_ledger_written": False,
        "live_trading_enabled": False,
        "reason": "Live order execution is intentionally disabled; this role only reports a plan.",
    }
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "desk": "Nobitex Hunter — four-role desk",
        "decision": "PAPER_PLAN_AVAILABLE" if allowed else "NO_ENTRY",
        "roles": {
            "market_hunter": hunter,
            "strategy_analyst": strategist,
            "risk_manager": risk,
            "execution_operator": execution,
        },
        "summary": {
            "opportunities": len(proposals),
            "risk_approved": len(allowed),
            "risk_rejected": len(blocked),
            "orders_submitted": 0,
            "live_trading_enabled": False,
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the four-role Nobitex Hunter desk (read-only)")
    parser.add_argument("--state", default=os.path.expanduser("~/nobitex_hunter/state.json"))
    parser.add_argument("--trades", default=os.path.expanduser("~/nobitex_hunter/trades.csv"))
    parser.add_argument("--trade-size", type=float, default=10_000_000)
    parser.add_argument("--top", type=int, default=15)
    args = parser.parse_args()
    cycle = run_cycle(args.state, args.trades, trade_size=args.trade_size, top_n=args.top)
    print(json.dumps(build_team_report(cycle), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
