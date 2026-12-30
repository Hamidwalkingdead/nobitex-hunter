"""Connect depth-weighted paper fills to the isolated append-only ledger.

The caller supplies a previously fetched public order book. This module has no
network access and never sends an exchange order.
"""
from __future__ import annotations

from execution_model import simulate_market_fill
from paper_ledger import commit_event


def record_paper_fill(orderbook, action, market, *, event_id, event_time,
                      events_path, snapshot_path, initial_balance,
                      quote_notional=None, quantity=None, fee_rate=0.0025,
                      max_slippage_rate=0.005, max_age_seconds=30,
                      now_ms=None, metadata=None):
    fill = simulate_market_fill(
        orderbook, action, market,
        quote_notional=quote_notional,
        quantity=quantity,
        fee_rate=fee_rate,
        max_slippage_rate=max_slippage_rate,
        max_age_seconds=max_age_seconds,
        now_ms=now_ms,
    )
    event = {
        "event_id": event_id,
        "time": event_time,
        "action": fill["action"],
        "market": fill["market"],
        "price": fill["price"],
        "quantity": fill["quantity"],
        "fee": fill["fee"],
    }
    if metadata is not None:
        if not isinstance(metadata, dict):
            raise ValueError("paper fill metadata must be an object")
        event["metadata"] = dict(metadata)
    committed = commit_event(event, events_path, snapshot_path, initial_balance)
    return {
        "mode": "PAPER_FILL_RECORDED",
        "fill": fill,
        "duplicate_event": committed["duplicate"],
        "state": committed["state"],
        "orders_submitted": 0,
        "new_event_appended": not committed["duplicate"],
        "snapshot_refreshed": True,
    }
