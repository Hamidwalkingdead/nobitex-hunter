"""Read-only live quote and exit monitor for existing paper positions.

Reads state.json, fetches executable public order-book quotes for every open
position (including markets outside scanner top-N), and prints decisions.
It never changes state/trades and never places orders.
"""
from __future__ import annotations

import argparse
import json
import os
import time

from market_data import fetch_position_quotes
from position_manager import evaluate_positions


def monitor_state(state_path, now_ms=None):
    with open(state_path, encoding="utf-8") as handle:
        state = json.load(handle)
    positions = state.get("positions", [])
    if not isinstance(positions, list):
        raise ValueError("state.positions must be a list")

    now_ms = int(time.time() * 1000) if now_ms is None else int(now_ms)
    fetched = fetch_position_quotes(positions, now_ms=now_ms)
    evaluation = evaluate_positions(positions, fetched["quotes"], now_ms)
    return {
        "open_position_count": len(positions),
        "quoted_position_count": len(fetched["quotes"]),
        "quote_errors": fetched["errors"],
        "bulk_orderbook_market_count": fetched["bulk_market_count"],
        "fallback_markets": fetched["fallback_markets"],
        "entry_allowed": evaluation["entry_allowed"],
        "exit_markets": evaluation["exit_markets"],
        "entry_block_reasons": evaluation["entry_block_reasons"],
        "stale_markets": evaluation["stale_markets"],
        "positions": evaluation["positions"],
        "mode": "READ_ONLY_PAPER_POSITION_MONITOR",
    }


def main():
    parser = argparse.ArgumentParser(description="Read-only monitor for open paper positions")
    parser.add_argument("--state", default=os.path.expanduser("~/nobitex_hunter/state.json"))
    args = parser.parse_args()
    print(json.dumps(monitor_state(args.state), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
