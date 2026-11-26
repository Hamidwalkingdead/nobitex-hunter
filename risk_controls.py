"""Fail-closed paper-only portfolio and daily risk gates."""
from __future__ import annotations

import math
from datetime import datetime


def daily_realized_pnl(trades, day=None, timezone_info=None):
    day = day or datetime.now().date()
    total = 0.0
    for row in trades:
        if (row.get("action") or "").upper() != "SELL":
            continue
        try:
            stamp = datetime.fromisoformat(row["time"].replace("Z", "+00:00"))
            pnl = float(row["net_profit"])
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise ValueError("invalid SELL row in trade ledger") from exc
        if not math.isfinite(pnl):
            raise ValueError("non-finite SELL profit in trade ledger")
        if timezone_info is not None:
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=timezone_info)
            else:
                stamp = stamp.astimezone(timezone_info)
        if stamp.date() == day:
            total += pnl
    if not math.isfinite(total):
        raise ValueError("non-finite daily realized P&L")
    return total


def evaluate_entry_risk(state, trades, market, trade_size,
                         initial_balance=100_000_000,
                         max_open_positions=5,
                         max_total_exposure_ratio=0.50,
                         max_daily_loss_ratio=0.02,
                         max_consecutive_losses=3,
                         cooldown_minutes=30,
                         now=None):
    now = now or datetime.now()
    reasons = []

    try:
        balance = float(state.get("balance", 0))
        trade_size = float(trade_size)
        initial_balance = float(initial_balance)
        exposure_limit = float(max_total_exposure_ratio)
        daily_loss_limit = float(max_daily_loss_ratio)
        if not all(math.isfinite(x) for x in (
            balance, trade_size, initial_balance, exposure_limit, daily_loss_limit
        )):
            raise ValueError("non-finite portfolio/risk value")
        if balance < 0 or trade_size <= 0 or initial_balance <= 0:
            raise ValueError("invalid balance, trade size, or initial balance")
        if not 0 < exposure_limit <= 1 or not 0 < daily_loss_limit < 1:
            raise ValueError("invalid risk ratio")
    except (AttributeError, TypeError, ValueError):
        return {
            "allowed": False,
            "reasons": ["invalid_portfolio_or_risk_input"],
            "daily_realized_pnl": None,
            "current_exposure": None,
            "projected_exposure": None,
            "free_balance": None,
        }

    positions = state.get("positions")
    if not isinstance(positions, list):
        return {
            "allowed": False,
            "reasons": ["invalid_portfolio_state"],
            "daily_realized_pnl": None,
            "current_exposure": None,
            "projected_exposure": None,
            "free_balance": balance,
        }

    exposure = 0.0
    for position in positions:
        try:
            amount = float(position["amount"])
            if not math.isfinite(amount) or amount < 0:
                raise ValueError("invalid position amount")
            exposure += amount
        except (KeyError, TypeError, ValueError):
            return {
                "allowed": False,
                "reasons": ["invalid_portfolio_state"],
                "daily_realized_pnl": None,
                "current_exposure": None,
                "projected_exposure": None,
                "free_balance": balance,
            }

    if not math.isfinite(exposure):
        return {
            "allowed": False,
            "reasons": ["invalid_portfolio_state"],
            "daily_realized_pnl": None,
            "current_exposure": None,
            "projected_exposure": None,
            "free_balance": balance,
        }

    if market in {p.get("market") for p in positions}:
        reasons.append("market_already_open")
    if len(positions) >= max_open_positions:
        reasons.append("max_open_positions")
    if balance < trade_size:
        reasons.append("insufficient_free_balance")

    if exposure + trade_size > initial_balance * exposure_limit:
        reasons.append("max_total_exposure")

    try:
        today_pnl = daily_realized_pnl(trades, now.date(), now.tzinfo)
    except (TypeError, ValueError):
        today_pnl = None
        reasons.append("invalid_trade_ledger")
    if today_pnl is not None and today_pnl <= -(initial_balance * daily_loss_limit):
        reasons.append("daily_loss_limit")

    sell_rows = [r for r in trades if (r.get("action") or "").upper() == "SELL"]
    recent_losses = 0
    for row in reversed(sell_rows):
        try:
            pnl = float(row["net_profit"])
            if not math.isfinite(pnl):
                raise ValueError("non-finite trade profit")
        except (KeyError, TypeError, ValueError):
            reasons.append("invalid_trade_ledger")
            break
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
            if not math.isfinite(pnl):
                raise ValueError("non-finite trade profit")
            if stamp.tzinfo is None and now.tzinfo is not None:
                stamp = stamp.replace(tzinfo=now.tzinfo)
            elif stamp.tzinfo is not None and now.tzinfo is not None:
                stamp = stamp.astimezone(now.tzinfo)
            elapsed = (now - stamp).total_seconds() / 60.0
            if pnl < 0 and 0 <= elapsed < cooldown_minutes:
                reasons.append("market_cooldown")
            break
        except (KeyError, TypeError, ValueError, AttributeError):
            reasons.append("invalid_trade_ledger")
            break

    return {
        "allowed": not reasons,
        "reasons": list(dict.fromkeys(reasons)),
        "daily_realized_pnl": today_pnl,
        "current_exposure": exposure,
        "projected_exposure": exposure + trade_size,
        "free_balance": balance,
    }
