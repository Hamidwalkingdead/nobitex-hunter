"""Read-only paper-cycle coordinator.

Combines the live opportunity scanner, open-position monitor, and portfolio
risk checks. It only proposes entries; it never changes state/trades or sends
exchange orders.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
from datetime import datetime

from position_monitor import monitor_state
from risk_controls import evaluate_entry_risk
from scanner import scan_once


def load_state_and_trades(state_path, trades_path):
    with open(state_path, encoding="utf-8") as handle:
        state = json.load(handle)
    if not isinstance(state, dict) or not isinstance(state.get("positions", []), list):
        raise ValueError("invalid paper state")
    if not isinstance(state.get("balance"), (int, float)):
        raise ValueError("state.balance must be numeric")
    with open(trades_path, newline="", encoding="utf-8") as handle:
        trades = list(csv.DictReader(handle))
    return state, trades


def run_cycle(state_path, trades_path, trade_size=10_000_000, top_n=15,
              max_spread=0.004, min_net_return=0.002,
              initial_balance=100_000_000):
    if trade_size <= 0 or top_n < 1:
        raise ValueError("trade_size and top_n must be positive")

    state, trades = load_state_and_trades(state_path, trades_path)
    try:
        monitor = monitor_state(state_path)
    except Exception as exc:
        return {
            "mode": "READ_ONLY_PAPER_CYCLE",
            "open_position_count": None,
            "pending_exit_markets": [],
            "entry_gate_open": False,
            "scanner_eligible_count": 0,
            "proposals": [],
            "scan_errors": [],
            "monitor_quote_errors": [{"market": "*", "error": str(exc)[:180]}],
            "fatal_gate_error": "position_monitor_failed",
            "orders_submitted": 0,
            "state_or_ledger_written": False,
        }

    try:
        scan = scan_once(
            trade_notional=trade_size,
            top_n=top_n,
            max_spread=max_spread,
            min_net_return=min_net_return,
        )
    except Exception as exc:
        return {
            "mode": "READ_ONLY_PAPER_CYCLE",
            "open_position_count": monitor["open_position_count"],
            "pending_exit_markets": monitor.get("exit_markets", []),
            "entry_gate_open": False,
            "scanner_eligible_count": 0,
            "proposals": [],
            "scan_errors": [{"market": "*", "error": str(exc)[:180]}],
            "monitor_quote_errors": monitor.get("quote_errors", []),
            "fatal_gate_error": "market_scanner_failed",
            "orders_submitted": 0,
            "state_or_ledger_written": False,
        }

    proposals = []
    for candidate in scan["ranked"]:
        if not candidate.get("eligible"):
            continue
        try:
            risk = evaluate_entry_risk(
                state, trades, candidate["market"], trade_size,
                initial_balance=initial_balance,
                now=datetime.now().astimezone(),
            )
            risk_allowed = bool(risk["allowed"])
            risk_reasons = list(risk["reasons"])
        except Exception as exc:
            risk_allowed = False
            risk_reasons = ["risk_evaluation_failed"]
        allowed = bool(monitor["entry_allowed"] and risk_allowed)
        reasons = list(monitor.get("entry_block_reasons", []))
        reasons.extend(risk_reasons)
        proposals.append({
            "market": candidate["market"],
            "score": candidate["score"],
            "expected_net_return": candidate["expected_net_return"],
            "expected_net_profit": candidate["expected_net_profit"],
            "allowed": allowed,
            "block_reasons": reasons,
        })

    return {
        "mode": "READ_ONLY_PAPER_CYCLE",
        "open_position_count": monitor["open_position_count"],
        "pending_exit_markets": monitor.get("exit_markets", []),
        "entry_gate_open": monitor["entry_allowed"],
        "scanner_eligible_count": scan["eligible_count"],
        "proposals": proposals,
        "scan_errors": scan["errors"],
        "monitor_quote_errors": monitor["quote_errors"],
        "orders_submitted": 0,
        "state_or_ledger_written": False,
    }


def main():
    parser = argparse.ArgumentParser(description="Read-only paper-cycle coordinator")
    parser.add_argument("--state", default=os.path.expanduser("~/nobitex_hunter/state.json"))
    parser.add_argument("--trades", default=os.path.expanduser("~/nobitex_hunter/trades.csv"))
    parser.add_argument("--trade-size", type=float, default=10_000_000)
    parser.add_argument("--top", type=int, default=15)
    parser.add_argument("--max-spread", type=float, default=0.004)
    parser.add_argument("--min-net-return", type=float, default=0.002)
    args = parser.parse_args()
    result = run_cycle(
        args.state, args.trades, args.trade_size, args.top,
        args.max_spread, args.min_net_return,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
