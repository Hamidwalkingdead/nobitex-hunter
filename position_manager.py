"""Read-only paper-position monitor with stale-quote protection.

This module decides whether a paper position should be marked for exit.
It never writes state, appends trades, or submits exchange orders.
"""
from __future__ import annotations

from engine_core import round_trip_pnl


def evaluate_positions(
    positions,
    prices,
    now_ms,
    max_age_seconds=30,
    stop_net_return=-0.008,
    take_net_return=0.012,
    max_hold_seconds=10800,
    buy_fee_rate=0.0025,
    sell_fee_rate=0.0025,
    buy_slippage_rate=0.0005,
    sell_slippage_rate=0.0005,
):
    """Evaluate every open position using a fresh executable bid.

    prices maps market -> {bid, ask, last_update} where last_update is Unix ms.
    A missing/stale quote blocks new entries globally, but does not prevent
    valid positions from receiving their own exit decision.
    """
    if max_age_seconds <= 0 or max_hold_seconds <= 0:
        raise ValueError("age limits must be positive")
    if stop_net_return >= 0 or take_net_return <= 0:
        raise ValueError("stop must be negative and take-profit positive")

    results = []
    stale_markets = []
    for position in positions:
        market = position.get("market")
        quote = prices.get(market)
        if not isinstance(quote, dict):
            stale_markets.append(market)
            results.append({
                "market": market, "action": "HOLD",
                "reason": "missing_quote", "net_profit": None,
                "net_return": None, "age_seconds": None,
            })
            continue

        try:
            bid = float(quote["bid"])
            ask = float(quote["ask"])
            stamp = int(quote["last_update"])
            entry = float(position["entry"])
            amount = float(position["amount"])
            opened = float(position["opened"])
        except (KeyError, TypeError, ValueError):
            stale_markets.append(market)
            results.append({
                "market": market, "action": "HOLD",
                "reason": "invalid_quote_or_position", "net_profit": None,
                "net_return": None, "age_seconds": None,
            })
            continue

        age_of_quote = (int(now_ms) - stamp) / 1000.0
        if (bid <= 0 or ask < bid or entry <= 0 or amount <= 0
                or stamp <= 0 or age_of_quote < -5
                or age_of_quote > max_age_seconds):
            stale_markets.append(market)
            results.append({
                "market": market, "action": "HOLD",
                "reason": "stale_or_invalid_quote", "net_profit": None,
                "net_return": None, "age_seconds": max(0.0, (int(now_ms) / 1000.0) - opened),
            })
            continue

        economics = round_trip_pnl(
            amount, entry, bid,
            buy_fee_rate, sell_fee_rate,
            buy_slippage_rate, sell_slippage_rate,
        )
        age_seconds = max(0.0, int(now_ms) / 1000.0 - opened)
        reason = "hold"
        if economics["net_return"] <= stop_net_return:
            reason = "net_stop_loss"
        elif economics["net_return"] >= take_net_return:
            reason = "net_take_profit"
        elif age_seconds >= max_hold_seconds:
            reason = "max_holding_time"

        results.append({
            "market": market,
            "action": "EXIT" if reason != "hold" else "HOLD",
            "reason": reason,
            "net_profit": economics["net_profit"],
            "net_return": economics["net_return"],
            "age_seconds": age_seconds,
            "quote_age_seconds": max(0.0, age_of_quote),
        })

    exit_markets = [row["market"] for row in results if row["action"] == "EXIT"]
    entry_block_reasons = []
    if stale_markets:
        entry_block_reasons.append("stale_or_missing_position_quotes")
    if exit_markets:
        entry_block_reasons.append("pending_position_exits")

    return {
        "positions": results,
        "stale_markets": stale_markets,
        "exit_markets": exit_markets,
        "entry_block_reasons": entry_block_reasons,
        "entry_allowed": not entry_block_reasons,
        "mode": "READ_ONLY_PAPER_POSITION_MONITOR",
    }
