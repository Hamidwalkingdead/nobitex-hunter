"""Paper-only portfolio and daily risk gates. No order execution."""
from __future__ import annotations
from datetime import datetime, timezone


def daily_realized_pnl(trades, day=None):
    day = day or datetime.now(timezone.utc).date()
    total = 0.0
    for row in trades:
        if (row.get("action") or "").upper() != "SELL":
            continue
        try:
            stamp = datetime.fromisoformat(row["time"].replace("Z", "+00:00"))
            if stamp.date() == day:
                total += float(row["net_profit"])
        except (KeyError, TypeError, ValueError):
            continue
    return total


def evaluate_entry_risk(state, trades, market, trade_size,
                         initial_balance=100_000_000,
                         max_open_positions=5,
                         max_total_exposure_ratio=0.50,
                         max_daily_loss_ratio=0.02,
                         max_consecutive_losses=3,
                         cooldown_minutes=30,
                         now=None):
    now = now or datetime.now(timezone.utc)
    positions = state.get("positions", [])
    balance = float(state.get("balance", 0))
    trade_size = float(trade_size)
    reasons = []

    if trade_size <= 0:
        reasons.append("invalid_trade_size")
    if market in {p.get("market") for p in positions}:
        reasons.append("market_already_open")
    if len(positions) >= max_open_positions:
        reasons.append("max_open_positions")
    if balance < trade_size:
        reasons.append("insufficient_free_balance")

    exposure = sum(float(p.get("amount", 0)) for p in positions)
    if exposure + trade_size > initial_balance * max_total_exposure_ratio:
        reasons.append("max_total_exposure")

    today_pnl = daily_realized_pnl(trades, now.date())
    if today_pnl <= -(initial_balance * max_daily_loss_ratio):
        reasons.append("daily_loss_limit")

    sell_rows = [r for r in trades if (r.get("action") or "").upper() == "SELL"]
    recent_losses = 0
    for row in reversed(sell_rows):
        try:
            pnl = float(row["net_profit"])
        except (KeyError, TypeError, ValueError):
            continue
        if pnl < 0:
            recent_losses += 1
        else:
            break
    if recent_losses >= max_consecutive_losses:
        reasons.append("consecutive_loss_limit")

    for row in reversed(trades):
        if row.get("market") != market or (row.get("action") or "").upper() != "SELL":
            continue
        try:
            pnl = float(row["net_profit"])
            stamp = datetime.fromisoformat(row["time"].replace("Z", "+00:00"))
            if stamp.tzinfo is None and now.tzinfo is not None:
                stamp = stamp.replace(tzinfo=now.tzinfo)
            elapsed = (now - stamp).total_seconds() / 60.0
            if pnl < 0 and 0 <= elapsed < cooldown_minutes:
                reasons.append("market_cooldown")
            break
        except (KeyError, TypeError, ValueError):
            continue

    return {
        "allowed": not reasons,
        "reasons": reasons,
        "daily_realized_pnl": today_pnl,
        "current_exposure": exposure,
        "projected_exposure": exposure + trade_size,
        "free_balance": balance,
    }
