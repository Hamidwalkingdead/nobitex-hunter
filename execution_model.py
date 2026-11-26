"""Conservative paper-fill simulator using public order-book depth only.

It estimates a complete market fill or rejects it. It never submits orders.
"""
from __future__ import annotations

import math


def _finite(value, label, *, positive=False, nonnegative=False):
    if isinstance(value, bool):
        raise ValueError(label + " must not be boolean")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(label + " must be numeric") from exc
    if not math.isfinite(number):
        raise ValueError(label + " must be finite")
    if positive and number <= 0:
        raise ValueError(label + " must be positive")
    if nonnegative and number < 0:
        raise ValueError(label + " must be non-negative")
    return number


def _levels(raw, side):
    if not isinstance(raw, list) or not raw:
        raise ValueError("empty " + side + " order book")
    levels = []
    for row in raw:
        if not isinstance(row, (list, tuple)) or len(row) < 2:
            raise ValueError("malformed " + side + " order-book level")
        price = _finite(row[0], side + " price", positive=True)
        quantity = _finite(row[1], side + " quantity", positive=True)
        levels.append((price, quantity))
    prices = [level[0] for level in levels]
    expected = sorted(prices, reverse=(side == "bids"))
    if prices != expected:
        raise ValueError(side + " order-book levels are not price-sorted")
    return levels


def simulate_market_fill(orderbook, action, market, *, quote_notional=None,
                         quantity=None, fee_rate=0.0025,
                         max_slippage_rate=0.005, max_age_seconds=30,
                         now_ms=None):
    """Return a complete depth-weighted fill or raise ValueError.

    BUY consumes asks for a quote-currency notional before fees.
    SELL consumes bids for an asset quantity.
    The returned price is VWAP and fee is denominated in RLS.
    """
    import time

    action = str(action).upper()
    if action not in ("BUY", "SELL"):
        raise ValueError("action must be BUY or SELL")
    if not isinstance(market, str) or not market.endswith("-rls"):
        raise ValueError("only RLS spot markets are supported")
    fee_rate = _finite(fee_rate, "fee_rate", nonnegative=True)
    max_slippage_rate = _finite(max_slippage_rate, "max_slippage_rate", nonnegative=True)
    max_age_seconds = _finite(max_age_seconds, "max_age_seconds", positive=True)
    if fee_rate >= 1:
        raise ValueError("fee_rate must be below 100%")
    now_ms = int(time.time() * 1000) if now_ms is None else now_ms
    if isinstance(now_ms, bool) or not isinstance(now_ms, int):
        raise ValueError("now_ms must be an integer timestamp")
    if not isinstance(orderbook, dict):
        raise ValueError("orderbook must be an object")
    stamp = orderbook.get("last_update")
    if isinstance(stamp, bool) or not isinstance(stamp, int) or stamp <= 0:
        raise ValueError("invalid order-book timestamp")
    age_ms = now_ms - stamp
    if age_ms < -5000 or age_ms > max_age_seconds * 1000:
        raise ValueError("stale or future order book")

    bids = _levels(orderbook.get("bids"), "bids")
    asks = _levels(orderbook.get("asks"), "asks")
    best_bid, best_ask = bids[0][0], asks[0][0]
    if best_bid >= best_ask:
        raise ValueError("crossed or locked order book")

    if action == "BUY":
        target = _finite(quote_notional, "quote_notional", positive=True)
        remaining = target
        filled_quantity = 0.0
        gross_quote = 0.0
        for price, available in asks:
            take_quantity = min(available, remaining / price)
            spent = take_quantity * price
            filled_quantity += take_quantity
            gross_quote += spent
            remaining -= spent
            if remaining <= max(1e-9, target * 1e-12):
                break
        if remaining > max(1e-9, target * 1e-12):
            raise ValueError("insufficient ask depth for complete paper fill")
        vwap = gross_quote / filled_quantity
        slippage = vwap / best_ask - 1.0
    else:
        target = _finite(quantity, "quantity", positive=True)
        remaining = target
        filled_quantity = 0.0
        gross_quote = 0.0
        for price, available in bids:
            take_quantity = min(available, remaining)
            filled_quantity += take_quantity
            gross_quote += take_quantity * price
            remaining -= take_quantity
            if remaining <= max(1e-12, target * 1e-12):
                break
        if remaining > max(1e-12, target * 1e-12):
            raise ValueError("insufficient bid depth for complete paper fill")
        vwap = gross_quote / filled_quantity
        slippage = 1.0 - vwap / best_bid

    if not math.isfinite(vwap) or not math.isfinite(slippage) or slippage < -1e-12:
        raise ValueError("invalid simulated fill economics")
    slippage = max(0.0, slippage)
    if slippage > max_slippage_rate:
        raise ValueError("paper fill slippage exceeds configured limit")
    fee = gross_quote * fee_rate
    if not math.isfinite(fee):
        raise ValueError("simulated fee overflow")
    return {
        "action": action,
        "market": market.lower(),
        "price": vwap,
        "quantity": filled_quantity,
        "notional": gross_quote,
        "fee": fee,
        "slippage_rate": slippage,
        "best_bid": best_bid,
        "best_ask": best_ask,
        "book_timestamp": stamp,
        "book_age_seconds": max(0.0, age_ms / 1000.0),
        "mode": "DEPTH_WEIGHTED_PAPER_FILL_ONLY",
        "orders_submitted": 0,
    }
