"""Conservative OHLCV-only historical backtest.

Important: Nobitex public candle history does not provide historical order books.
Spread and slippage are therefore explicit assumptions, not observed historical
execution costs. This module is research-only and never writes the paper ledger.
"""
from __future__ import annotations

import math
from collections import defaultdict

from engine_core import ema, rsi_wilder, round_trip_pnl, net_exit_price


def _valid_candles(candles):
    if not isinstance(candles, list):
        raise ValueError("candles must be a list")
    rows = []
    previous = None
    for row in candles:
        try:
            stamp = int(row["time"])
            opn, high, low, close, volume = (
                float(row["open"]), float(row["high"]), float(row["low"]),
                float(row["close"]), float(row["volume"])
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("invalid OHLCV candle") from exc
        if not all(math.isfinite(x) for x in (opn, high, low, close, volume)):
            raise ValueError("non-finite OHLCV candle")
        if min(opn, high, low, close) <= 0 or volume < 0:
            raise ValueError("non-positive price or negative volume")
        if high < max(opn, low, close) or low > min(opn, close):
            raise ValueError("inconsistent OHLC candle")
        if previous is not None and stamp <= previous:
            raise ValueError("candles must have unique ascending timestamps")
        previous = stamp
        rows.append({"time": stamp, "open": opn, "high": high,
                     "low": low, "close": close, "volume": volume})
    return rows


def _signal(closes, volumes):
    if len(closes) < 55 or len(volumes) < 20:
        return False
    e20, e50 = ema(closes, 20), ema(closes, 50)
    strength = rsi_wilder(closes, 14)
    momentum3 = closes[-1] / closes[-4] - 1.0
    momentum6 = closes[-1] / closes[-7] - 1.0
    baseline = sorted(volumes[-20:])[9:11]
    median_volume = sum(baseline) / 2.0
    volume_ratio = sum(volumes[-3:]) / 3.0 / median_volume if median_volume > 0 else 0.0
    returns = [closes[i] / closes[i - 1] - 1.0 for i in range(len(closes) - 20, len(closes))]
    mean_return = sum(returns) / len(returns)
    volatility = math.sqrt(sum((x - mean_return) ** 2 for x in returns) / len(returns))
    return (
        e20 > e50 and closes[-1] > e20 and 50 <= strength <= 68
        and momentum3 > 0 and momentum6 > 0 and volume_ratio >= 1.0
        and 0.001 <= volatility <= 0.02
    )


def _net_trigger_price(entry, target_return, buy_fee, sell_fee,
                       spread_rate, slippage_rate):
    half_spread = spread_rate / 2.0
    buy_cost = (1.0 + half_spread) * (1.0 + slippage_rate) - 1.0
    sell_cost = 1.0 - (1.0 - half_spread) * (1.0 - slippage_rate)
    return net_exit_price(entry, target_return, buy_fee, sell_fee,
                          buy_cost, sell_cost)


def backtest_market(candles, market="unknown", initial_balance=100_000_000,
                    trade_size=10_000_000, buy_fee=0.0025, sell_fee=0.0025,
                    spread_rate=0.004, slippage_rate=0.0005,
                    stop_net_return=-0.02, take_net_return=0.012,
                    max_hold_candles=36, cooldown_candles=6,
                    max_daily_loss_ratio=0.02, max_consecutive_losses=3):
    """Replay one market with next-open fills, stop-first exits, and adverse intrabar drawdown."""
    rows = _valid_candles(candles)
    try:
        initial_balance, trade_size, buy_fee, sell_fee, spread_rate, \
            slippage_rate, stop_net_return, take_net_return, \
            max_daily_loss_ratio = map(float, (
                initial_balance, trade_size, buy_fee, sell_fee, spread_rate,
                slippage_rate, stop_net_return, take_net_return,
                max_daily_loss_ratio,
            ))
    except (TypeError, ValueError) as exc:
        raise ValueError("backtest parameters must be numeric") from exc
    numeric = (initial_balance, trade_size, buy_fee, sell_fee, spread_rate,
               slippage_rate, stop_net_return, take_net_return,
               max_daily_loss_ratio)
    if not all(math.isfinite(x) for x in numeric):
        raise ValueError("backtest parameters must be finite")
    if initial_balance <= 0 or trade_size <= 0 or trade_size > initial_balance:
        raise ValueError("invalid balance or trade size")
    if any(x < 0 or x >= 1 for x in (buy_fee, sell_fee, spread_rate, slippage_rate)):
        raise ValueError("invalid fee, spread, or slippage rate")
    if stop_net_return >= 0 or take_net_return <= 0:
        raise ValueError("stop must be negative and target positive")
    if (not isinstance(max_hold_candles, int) or isinstance(max_hold_candles, bool)
            or not isinstance(cooldown_candles, int) or isinstance(cooldown_candles, bool)
            or not isinstance(max_consecutive_losses, int) or isinstance(max_consecutive_losses, bool)
            or max_hold_candles < 1 or cooldown_candles < 0 or max_consecutive_losses < 1):
        raise ValueError("invalid holding, cooldown, or loss limit")
    if not 0 < max_daily_loss_ratio < 1:
        raise ValueError("invalid daily loss limit")

    balance = float(initial_balance)
    peak = balance
    max_drawdown = 0.0
    trades = []
    position = None
    cooldown_until = -1
    daily_pnl = defaultdict(float)
    consecutive_losses = 0
    blocked_daily = set()
    half_spread = spread_rate / 2.0

    for i, candle in enumerate(rows):
        if position is not None:
            entry = position["entry"]
            stop_price = _net_trigger_price(
                entry, stop_net_return, buy_fee, sell_fee, spread_rate, slippage_rate
            )
            target_price = _net_trigger_price(
                entry, take_net_return, buy_fee, sell_fee, spread_rate, slippage_rate
            )
            exit_price, reason = None, None
            stop_hit = candle["low"] <= stop_price
            target_hit = candle["high"] >= target_price
            if stop_hit:
                exit_price = min(candle["open"], stop_price)
                reason = "stop_loss"
            elif target_hit:
                exit_price = max(candle["open"], target_price)
                reason = "take_profit"
            elif i - position["entry_index"] >= max_hold_candles:
                exit_price = candle["close"]
                reason = "max_holding_time"

            # Mark the open position at the adverse intrabar price for drawdown.
            # A stop fill uses its modeled execution price rather than the candle low.
            mark_price = exit_price if reason == "stop_loss" else candle["low"]
            mark_economics = round_trip_pnl(
                trade_size, entry * (1.0 + half_spread),
                mark_price * (1.0 - half_spread),
                buy_fee, sell_fee, slippage_rate, slippage_rate
            )
            adverse_equity = balance + mark_economics["net_profit"]
            max_drawdown = max(max_drawdown, (peak - adverse_equity) / peak)
            if exit_price is None:
                close_economics = round_trip_pnl(
                    trade_size, entry * (1.0 + half_spread),
                    candle["close"] * (1.0 - half_spread),
                    buy_fee, sell_fee, slippage_rate, slippage_rate
                )
                peak = max(peak, balance + close_economics["net_profit"])

            if exit_price is not None:
                # Half-spread is charged on both sides; slippage is additional.
                economics = round_trip_pnl(
                    trade_size, entry * (1.0 + half_spread),
                    exit_price * (1.0 - half_spread),
                    buy_fee, sell_fee, slippage_rate, slippage_rate
                )
                pnl = economics["net_profit"]
                balance += pnl
                day = candle["time"] // 86400
                daily_pnl[day] += pnl
                consecutive_losses = consecutive_losses + 1 if pnl < 0 else 0
                trades.append({
                    "market": market, "entry_time": position["entry_time"],
                    "exit_time": candle["time"], "entry_price": entry,
                    "exit_price": exit_price, "net_profit": pnl,
                    "net_return": pnl / trade_size, "reason": reason,
                    "balance_after": balance,
                })
                peak = max(peak, balance)
                max_drawdown = max(max_drawdown, (peak - balance) / peak)
                position = None
                cooldown_until = i + cooldown_candles
                if daily_pnl[day] <= -initial_balance * max_daily_loss_ratio:
                    blocked_daily.add(day)
                if consecutive_losses >= max_consecutive_losses:
                    break
                continue

        if position is None and i + 1 < len(rows) and i > cooldown_until:
            day = candle["time"] // 86400
            if day in blocked_daily or daily_pnl[day] <= -initial_balance * max_daily_loss_ratio:
                continue
            closes = [r["close"] for r in rows[:i + 1]]
            volumes = [r["volume"] for r in rows[:i + 1]]
            if _signal(closes, volumes) and balance >= trade_size:
                next_candle = rows[i + 1]
                position = {
                    "entry": next_candle["open"],
                    "entry_time": next_candle["time"],
                    "entry_index": i + 1,
                }

    if position is not None:
        last = rows[-1]
        exit_price = last["close"]
        economics = round_trip_pnl(
            trade_size, position["entry"] * (1.0 + half_spread),
            exit_price * (1.0 - half_spread),
            buy_fee, sell_fee, slippage_rate, slippage_rate
        )
        pnl = economics["net_profit"]
        balance += pnl
        day = last["time"] // 86400
        daily_pnl[day] += pnl
        consecutive_losses = consecutive_losses + 1 if pnl < 0 else 0
        peak = max(peak, balance)
        max_drawdown = max(max_drawdown, (peak - balance) / peak)
        trades.append({
            "market": market, "entry_time": position["entry_time"],
            "exit_time": last["time"], "entry_price": position["entry"],
            "exit_price": exit_price, "net_profit": pnl,
            "net_return": pnl / trade_size, "reason": "end_of_data",
            "balance_after": balance,
        })

    wins = sum(1 for trade in trades if trade["net_profit"] > 0)
    losses = sum(1 for trade in trades if trade["net_profit"] < 0)
    gross_profit = sum(t["net_profit"] for t in trades if t["net_profit"] > 0)
    gross_loss = -sum(t["net_profit"] for t in trades if t["net_profit"] < 0)
    return {
        "mode": "HISTORICAL_OHLCV_BACKTEST_ESTIMATED_COSTS",
        "market": market, "candles": len(rows), "trades": len(trades),
        "wins": wins, "losses": losses,
        "win_rate": wins / len(trades) if trades else 0.0,
        "net_profit": balance - initial_balance,
        "ending_balance": balance,
        "max_drawdown": max_drawdown,
        "drawdown_basis": "close_marked_peak_to_adverse_intrabar_low_including_open_position_pnl",
        "profit_factor": gross_profit / gross_loss if gross_loss else None,
        "assumptions": {
            "spread_rate": spread_rate, "slippage_rate": slippage_rate,
            "buy_fee": buy_fee, "sell_fee": sell_fee,
            "stop_net_return": stop_net_return,
            "take_net_return": take_net_return,
            "max_hold_candles": max_hold_candles,
            "entry_fill": "next_candle_open",
            "intrabar_priority": "stop_loss_before_take_profit",
            "historical_orderbook_available": False,
        },
        "trade_log": trades,
    }


def run_public_market_backtest(market, days=30, interval_minutes=5, **kwargs):
    """Fetch public closed candles, then run the local historical replay."""
    from market_data import fetch_closed_ohlcv
    if not isinstance(days, int) or isinstance(days, bool) or days < 1 or days > 365:
        raise ValueError("days must be between 1 and 365")
    if not isinstance(interval_minutes, int) or isinstance(interval_minutes, bool) or interval_minutes < 1:
        raise ValueError("interval_minutes must be positive")
    candles = fetch_closed_ohlcv(
        market, interval_minutes=interval_minutes,
        lookback_seconds=days * 86400,
    )
    result = backtest_market(candles, market=market, **kwargs)
    result["history_request"] = {
        "days": days, "interval_minutes": interval_minutes,
        "data_source": "Nobitex public OHLCV",
    }
    return result


if __name__ == "__main__":
    import argparse
    import json

    parser = argparse.ArgumentParser(description="Research-only Nobitex OHLCV backtest")
    parser.add_argument("--market", required=True, help="Example: btc-rls")
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--interval", type=int, default=5, help="Candle interval in minutes")
    parser.add_argument("--trade-size", type=float, default=10_000_000)
    args = parser.parse_args()
    result = run_public_market_backtest(
        args.market, days=args.days, interval_minutes=args.interval,
        trade_size=args.trade_size,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
