"""Read-only audit of paper-trading state and trade ledger."""
from __future__ import annotations
import argparse
import csv
import json
import os
from decimal import Decimal, InvalidOperation


def D(value, field):
    try:
        return Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError("invalid numeric field: " + field)


def audit_files(state_path, trades_path, start_balance=Decimal("100000000")):
    with open(state_path, encoding="utf-8") as f:
        state = json.load(f)
    with open(trades_path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    balance = D(state.get("balance"), "state.balance")
    state_profit = D(state.get("profit", 0), "state.profit")
    positions = state.get("positions", [])
    if not isinstance(positions, list):
        raise ValueError("state.positions must be a list")

    open_notional = Decimal("0")
    seen = set()
    duplicate_markets = []
    for pos in positions:
        market = pos.get("market")
        if market in seen:
            duplicate_markets.append(market)
        seen.add(market)
        open_notional += D(pos.get("amount"), "position.amount")

    closed_profit = Decimal("0")
    buy_count = sell_count = 0
    invalid_rows = []
    for index, row in enumerate(rows, start=2):
        action = (row.get("action") or "").upper()
        if action == "BUY":
            buy_count += 1
        elif action == "SELL":
            sell_count += 1
            try:
                closed_profit += D(row.get("net_profit"), "trades.net_profit")
            except ValueError:
                invalid_rows.append(index)
        else:
            invalid_rows.append(index)

    ledger_difference = state_profit - closed_profit
    ledger_tolerance = Decimal("0.5") * sell_count + Decimal("0.000001")
    equity_check = balance + open_notional
    expected_equity = start_balance + state_profit
    equity_difference = equity_check - expected_equity

    return {
        "buy_count": buy_count,
        "sell_count": sell_count,
        "open_positions": len(positions),
        "open_notional": str(open_notional),
        "balance": str(balance),
        "state_profit": str(state_profit),
        "csv_closed_profit": str(closed_profit),
        "ledger_difference": str(ledger_difference),
        "ledger_rounding_tolerance": str(ledger_tolerance),
        "equity_check": str(equity_check),
        "expected_equity": str(expected_equity),
        "equity_difference": str(equity_difference),
        "duplicate_markets": duplicate_markets,
        "invalid_rows": invalid_rows,
        "ledger_matches_state": abs(ledger_difference) <= ledger_tolerance,
        "equity_matches_state": abs(equity_difference) <= Decimal("0.000001"),
    }


def main():
    parser = argparse.ArgumentParser(description="Read-only paper bot accounting audit")
    parser.add_argument("--state", default=os.path.expanduser("~/nobitex_hunter/state.json"))
    parser.add_argument("--trades", default=os.path.expanduser("~/nobitex_hunter/trades.csv"))
    parser.add_argument("--start-balance", default="100000000")
    args = parser.parse_args()
    result = audit_files(args.state, args.trades, D(args.start_balance, "start_balance"))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
