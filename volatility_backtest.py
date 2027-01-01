"""Historical replay of the live 5-minute volatility-breakout signal.

Uses completed OHLCV candles, next-candle-open entries, adverse stop-first
intrabar handling, and explicit fee/spread/slippage assumptions. Research only.
"""
from __future__ import annotations

import math
from collections import defaultdict

from backtest import _net_trigger_price, _valid_candles
from engine_core import round_trip_pnl
from volatility_strategy import evaluate_volatility_breakout


def backtest_volatility_market(
    candles, market="unknown", initial_balance=50_000_000,
    trade_size=10_000_000, buy_fee=0.0025, sell_fee=0.0025,
    spread_rate=0.004, slippage_rate=0.0005,
    stop_net_return=-0.02, take_net_return=0.012,
    max_hold_candles=36, cooldown_candles=6,
    max_daily_loss_ratio=0.02, max_consecutive_losses=3,
):
    rows = _valid_candles(candles)
    numeric = (initial_balance, trade_size, buy_fee, sell_fee, spread_rate,
               slippage_rate, stop_net_return, take_net_return,
               max_daily_loss_ratio)
    try:
        values = tuple(float(value) for value in numeric)
    except (TypeError, ValueError) as exc:
        raise ValueError("backtest parameters must be numeric") from exc
    if not all(math.isfinite(value) for value in values):
        raise ValueError("backtest parameters must be finite")
    (initial_balance, trade_size, buy_fee, sell_fee, spread_rate,
     slippage_rate, stop_net_return, take_net_return,
     max_daily_loss_ratio) = values
    if initial_balance <= 0 or trade_size <= 0 or trade_size > initial_balance:
        raise ValueError("invalid balance or trade size")
    if any(value < 0 or value >= 1 for value in
           (buy_fee, sell_fee, spread_rate, slippage_rate)):
        raise ValueError("invalid fee, spread, or slippage")
    if not -1 < stop_net_return < 0 or not 0 < take_net_return < 1:
        raise ValueError("invalid stop or take-profit return")
    if (not isinstance(max_hold_candles, int) or isinstance(max_hold_candles, bool)
            or max_hold_candles < 1
            or not isinstance(cooldown_candles, int) or isinstance(cooldown_candles, bool)
            or cooldown_candles < 0
            or not isinstance(max_consecutive_losses, int)
            or isinstance(max_consecutive_losses, bool)
            or max_consecutive_losses < 1
            or not 0 < max_daily_loss_ratio < 1):
        raise ValueError("invalid risk limits")

    balance = initial_balance
    peak = balance
    max_drawdown = 0.0
    position = None
    trades = []
    daily_pnl = defaultdict(float)
    blocked_days = set()
    cooldown_until = -1
    consecutive_losses = 0
    half_spread = spread_rate / 2.0

    def economics(entry, exit_price):
        return round_trip_pnl(
            trade_size, entry * (1.0 + half_spread),
            exit_price * (1.0 - half_spread),
            buy_fee, sell_fee, slippage_rate, slippage_rate,
        )

    for index, candle in enumerate(rows):
        if position is not None:
            stop_price = _net_trigger_price(
                position["entry"], stop_net_return, buy_fee, sell_fee,
                spread_rate, slippage_rate,
            )
            target_price = _net_trigger_price(
                position["entry"], take_net_return, buy_fee, sell_fee,
                spread_rate, slippage_rate,
            )
            exit_price, reason = None, None
            if candle["low"] <= stop_price:
                exit_price, reason = min(candle["open"], stop_price), "stop_loss"
            elif candle["high"] >= target_price:
                exit_price, reason = max(candle["open"], target_price), "take_profit"
            elif index - position["entry_index"] >= max_hold_candles:
                exit_price, reason = candle["close"], "max_holding_time"

            mark = exit_price if reason == "stop_loss" else candle["low"]
            adverse = balance + economics(position["entry"], mark)["net_profit"]
            max_drawdown = max(max_drawdown, (peak - adverse) / peak)
            if exit_price is not None:
                result = economics(position["entry"], exit_price)
                pnl = result["net_profit"]
                balance += pnl
                day = candle["time"] // 86400
                daily_pnl[day] += pnl
                consecutive_losses = consecutive_losses + 1 if pnl < 0 else 0
                trades.append({
                    "market": market,
                    "entry_time": position["entry_time"],
                    "exit_time": candle["time"],
                    "entry_price": position["entry"],
                    "exit_price": exit_price,
                    "net_profit": pnl,
                    "net_return": result["net_return"],
                    "reason": reason,
                    "balance_after": balance,
                })
                peak = max(peak, balance)
                max_drawdown = max(max_drawdown, (peak - balance) / peak)
                position = None
                cooldown_until = index + cooldown_candles
                if daily_pnl[day] <= -initial_balance * max_daily_loss_ratio:
                    blocked_days.add(day)
                if consecutive_losses >= max_consecutive_losses:
                    break
                continue

        if position is None and index + 1 < len(rows) and index > cooldown_until:
            day = candle["time"] // 86400
            if day in blocked_days or daily_pnl[day] <= -initial_balance * max_daily_loss_ratio:
                continue
            try:
                signal = evaluate_volatility_breakout(rows[:index + 1])
            except ValueError:
                continue
            if signal["eligible"] and balance >= trade_size * (1.0 + buy_fee):
                following = rows[index + 1]
                position = {
                    "entry": following["open"],
                    "entry_time": following["time"],
                    "entry_index": index + 1,
                    "signal_score": signal["score"],
                    "signal_metrics": signal,
                }

    if position is not None:
        last = rows[-1]
        result = economics(position["entry"], last["close"])
        pnl = result["net_profit"]
        balance += pnl
        day = last["time"] // 86400
        daily_pnl[day] += pnl
        trades.append({
            "market": market, "entry_time": position["entry_time"],
            "exit_time": last["time"], "entry_price": position["entry"],
            "exit_price": last["close"], "net_profit": pnl,
            "net_return": result["net_return"], "reason": "end_of_data",
            "balance_after": balance,
        })
        peak = max(peak, balance)
        max_drawdown = max(max_drawdown, (peak - balance) / peak)

    wins = sum(trade["net_profit"] > 0 for trade in trades)
    losses = sum(trade["net_profit"] < 0 for trade in trades)
    gross_profit = sum(t["net_profit"] for t in trades if t["net_profit"] > 0)
    gross_loss = -sum(t["net_profit"] for t in trades if t["net_profit"] < 0)
    return {
        "mode": "HISTORICAL_VOLATILITY_BREAKOUT_BACKTEST_ESTIMATED_COSTS",
        "market": market, "candles": len(rows), "trades": len(trades),
        "wins": wins, "losses": losses,
        "win_rate": wins / len(trades) if trades else 0.0,
        "net_profit": balance - initial_balance,
        "ending_balance": balance, "max_drawdown": max_drawdown,
        "profit_factor": gross_profit / gross_loss if gross_loss else None,
        "assumptions": {
            "signal": "same evaluate_volatility_breakout used by live paper scanner",
            "entry_fill": "next_candle_open",
            "intrabar_priority": "stop_loss_before_take_profit",
            "spread_rate": spread_rate, "slippage_rate": slippage_rate,
            "buy_fee": buy_fee, "sell_fee": sell_fee,
            "historical_orderbook_available": False,
        },
        "trade_log": trades,
    }


def run_public_volatility_backtest(market, days=30, interval_minutes=5, **kwargs):
    from market_data import fetch_closed_ohlcv
    if not isinstance(days, int) or isinstance(days, bool) or not 1 <= days <= 365:
        raise ValueError("days must be between 1 and 365")
    if not isinstance(interval_minutes, int) or isinstance(interval_minutes, bool) or interval_minutes < 1:
        raise ValueError("interval_minutes must be a positive integer")
    candles = fetch_closed_ohlcv(
        market, interval_minutes=interval_minutes, lookback_seconds=days * 86400,
    )
    expected = days * 24 * 60 / interval_minutes
    minimum = math.ceil(expected * 0.80)
    if len(candles) < minimum:
        raise ValueError(
            "insufficient public candle history: received "
            + str(len(candles)) + ", expected at least " + str(minimum)
        )
    result = backtest_volatility_market(candles, market=market, **kwargs)
    result["history_request"] = {
        "days": days, "interval_minutes": interval_minutes,
        "data_source": "Nobitex public OHLCV",
        "expected_candles": expected, "minimum_candles": minimum,
        "coverage_ratio": len(candles) / expected,
    }
    return result


if __name__ == "__main__":
    import argparse
    import json
    parser = argparse.ArgumentParser(description="Research-only volatility breakout backtest")
    parser.add_argument("--market", required=True)
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--interval", type=int, default=5)
    parser.add_argument("--trade-size", type=float, default=10_000_000)
    args = parser.parse_args()
    report = run_public_volatility_backtest(
        args.market, days=args.days, interval_minutes=args.interval,
        trade_size=args.trade_size,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
