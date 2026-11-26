"""Pure, dependency-free calculations for Nobitex paper-trading engine v2.

All money values are in the quote currency's smallest unit (RLS for -rls markets).
This module never calls an exchange API and never places orders.
"""
from __future__ import annotations


def ema(values, period):
    if period < 1 or len(values) < period:
        raise ValueError("not enough values for EMA")
    alpha = 2.0 / (period + 1.0)
    value = float(values[0])
    for raw in values[1:]:
        value = float(raw) * alpha + value * (1.0 - alpha)
    return value


def rsi_wilder(values, period=14):
    if period < 1 or len(values) < period + 1:
        raise ValueError("not enough values for RSI")
    changes = [float(values[i]) - float(values[i - 1]) for i in range(1, len(values))]
    gains = [max(change, 0.0) for change in changes]
    losses = [max(-change, 0.0) for change in changes]
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    for gain, loss in zip(gains[period:], losses[period:]):
        avg_gain = ((period - 1) * avg_gain + gain) / period
        avg_loss = ((period - 1) * avg_loss + loss) / period
    if avg_loss == 0:
        return 100.0 if avg_gain > 0 else 50.0
    if avg_gain == 0:
        return 0.0
    rs = avg_gain / avg_loss
    return 100.0 - (100.0 / (1.0 + rs))


def closed_candles(timestamps, closes, interval_seconds, now=None):
    """Return only candles whose start + interval is <= now."""
    import time
    if len(timestamps) != len(closes):
        raise ValueError("timestamp/close length mismatch")
    if interval_seconds <= 0:
        raise ValueError("interval must be positive")
    now = time.time() if now is None else float(now)
    pairs = sorted((int(t), float(c)) for t, c in zip(timestamps, closes))
    if any(c <= 0 for _, c in pairs):
        raise ValueError("non-positive close")
    return [close for stamp, close in pairs if stamp + interval_seconds <= now]


def round_trip_pnl(notional, entry_price, exit_price,
                   buy_fee_rate, sell_fee_rate,
                   buy_slippage_rate=0.0, sell_slippage_rate=0.0):
    """Net P&L in quote units. notional is principal before fees."""
    values = (notional, entry_price, exit_price, buy_fee_rate,
              sell_fee_rate, buy_slippage_rate, sell_slippage_rate)
    if any(float(v) < 0 for v in values):
        raise ValueError("negative input")
    if notional <= 0 or entry_price <= 0 or exit_price <= 0:
        raise ValueError("notional and prices must be positive")
    if buy_fee_rate >= 1 or sell_fee_rate >= 1:
        raise ValueError("fee rate must be below 100%")
    if buy_slippage_rate >= 1 or sell_slippage_rate >= 1:
        raise ValueError("slippage rate must be below 100%")
    effective_buy = entry_price * (1.0 + buy_slippage_rate)
    effective_sell = exit_price * (1.0 - sell_slippage_rate)
    quantity = notional / effective_buy
    gross_proceeds = quantity * effective_sell
    buy_fee = notional * buy_fee_rate
    sell_fee = gross_proceeds * sell_fee_rate
    net = gross_proceeds - notional - buy_fee - sell_fee
    return {
        "quantity": quantity,
        "gross_proceeds": gross_proceeds,
        "buy_fee": buy_fee,
        "sell_fee": sell_fee,
        "net_profit": net,
        "net_return": net / notional,
    }


def spread_fraction(best_bid, best_ask):
    bid, ask = float(best_bid), float(best_ask)
    if bid <= 0 or ask <= 0 or ask < bid:
        raise ValueError("invalid bid/ask")
    return (ask - bid) / ask


def book_notional(levels, max_price=None, min_price=None):
    """Sum price*quantity for valid order-book levels inside optional bounds."""
    total = 0.0
    for level in levels:
        if len(level) < 2:
            continue
        price, quantity = float(level[0]), float(level[1])
        if price <= 0 or quantity <= 0:
            continue
        if max_price is not None and price > max_price:
            continue
        if min_price is not None and price < min_price:
            continue
        total += price * quantity
    return total


def net_exit_price(entry_price, target_net_return,
                   buy_fee_rate, sell_fee_rate,
                   buy_slippage_rate=0.0, sell_slippage_rate=0.0):
    """Solve approximate exit price required for a target net return."""
    if entry_price <= 0 or target_net_return <= -1:
        raise ValueError("invalid target or entry")
    if min(buy_fee_rate, sell_fee_rate, buy_slippage_rate, sell_slippage_rate) < 0:
        raise ValueError("negative cost")
    buy_effective = entry_price * (1.0 + buy_slippage_rate)
    numerator = (1.0 + buy_fee_rate + target_net_return) * buy_effective
    denominator = (1.0 - sell_fee_rate) * (1.0 - sell_slippage_rate)
    if denominator <= 0:
        raise ValueError("invalid sell costs")
    return numerator / denominator
