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


DEFAULT_SIGNAL_PARAMS = {
    "ema_fast": 20,
    "ema_slow": 50,
    "rsi_period": 14,
    "rsi_min": 50.0,
    "rsi_max": 68.0,
    "momentum3_min": 0.0,
    "momentum6_min": 0.0,
    "volume_period": 20,
    "volume_average_period": 3,
    "volume_ratio_min": 1.0,
    "volatility_period": 20,
    "volatility_min": 0.001,
    "volatility_max": 0.02,
    "strategy_type": "trend",
    "breakout_lookback": 20,
    "breakout_buffer": 0.001,
    "mean_reversion_zscore": 1.5,
    "mean_reversion_rsi_max": 35.0,
    "pullback_rsi_min": 40.0,
    "pullback_rsi_max": 62.0,
}


def normalize_signal_params(params=None):
    if params is None:
        params = {}
    if not isinstance(params, dict):
        raise ValueError("signal_params must be an object")
    unknown = set(params) - set(DEFAULT_SIGNAL_PARAMS)
    if unknown:
        raise ValueError("unknown signal parameters: " + ",".join(sorted(unknown)))
    result = dict(DEFAULT_SIGNAL_PARAMS)
    result.update(params)
    integer_keys = ("ema_fast", "ema_slow", "rsi_period", "volume_period",
                    "volume_average_period", "volatility_period", "breakout_lookback")
    for key in integer_keys:
        value = result[key]
        if not isinstance(value, int) or isinstance(value, bool):
            raise ValueError(key + " must be an integer")
    if (result["ema_fast"] < 2 or result["ema_slow"] <= result["ema_fast"]
            or result["rsi_period"] < 2 or result["volume_period"] < 2
            or result["volume_average_period"] < 1
            or result["volume_average_period"] > result["volume_period"]
            or result["volatility_period"] < 2 or result["breakout_lookback"] < 5):
        raise ValueError("invalid signal lookback windows")
    if result["strategy_type"] not in ("trend", "breakout", "mean_reversion", "pullback"):
        raise ValueError("unsupported strategy_type")
    float_keys = ("rsi_min", "rsi_max", "momentum3_min", "momentum6_min",
                  "volume_ratio_min", "volatility_min", "volatility_max",
                  "breakout_buffer", "mean_reversion_zscore",
                  "mean_reversion_rsi_max", "pullback_rsi_min", "pullback_rsi_max")
    for key in float_keys:
        value = result[key]
        if isinstance(value, bool):
            raise ValueError(key + " must not be boolean")
        try:
            result[key] = float(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(key + " must be numeric") from exc
        if not math.isfinite(result[key]):
            raise ValueError(key + " must be finite")
    if not (0 <= result["rsi_min"] < result["rsi_max"] <= 100):
        raise ValueError("invalid RSI bounds")
    if result["volume_ratio_min"] < 0 or result["breakout_buffer"] < 0:
        raise ValueError("volume ratio and breakout buffer must be non-negative")
    if not (0 <= result["volatility_min"] < result["volatility_max"] < 1):
        raise ValueError("invalid volatility bounds")
    if not (0 < result["mean_reversion_zscore"] <= 5
            and 0 <= result["mean_reversion_rsi_max"] <= 100
            and 0 <= result["pullback_rsi_min"] < result["pullback_rsi_max"] <= 100):
        raise ValueError("invalid strategy-specific signal bounds")
    return result


def _signal(closes, volumes, params=None):
    params = normalize_signal_params(params)
    minimum_history = max(
        params["ema_slow"] + 5,
        params["rsi_period"] + 2,
        params["volume_period"],
        params["volatility_period"] + 1,
        params["breakout_lookback"] + 1,
        7,
    )
    if len(closes) < minimum_history or len(volumes) < params["volume_period"]:
        return False
    fast = ema(closes, params["ema_fast"])
    slow = ema(closes, params["ema_slow"])
    strength = rsi_wilder(closes, params["rsi_period"])
    momentum3 = closes[-1] / closes[-4] - 1.0
    momentum6 = closes[-1] / closes[-7] - 1.0
    volume_window = sorted(volumes[-params["volume_period"]:])
    middle = len(volume_window) // 2
    if len(volume_window) % 2:
        median_volume = volume_window[middle]
    else:
        median_volume = (volume_window[middle - 1] + volume_window[middle]) / 2.0
    recent_volume = sum(volumes[-params["volume_average_period"]:]) / params["volume_average_period"]
    volume_ratio = recent_volume / median_volume if median_volume > 0 else 0.0
    period = params["volatility_period"]
    returns = [closes[i] / closes[i - 1] - 1.0 for i in range(len(closes) - period, len(closes))]
    mean_return = sum(returns) / len(returns)
    volatility = math.sqrt(sum((x - mean_return) ** 2 for x in returns) / len(returns))
    trend_filter = fast > slow
    common_filters = (
        volume_ratio >= params["volume_ratio_min"]
        and params["volatility_min"] <= volatility <= params["volatility_max"]
    )
    if params["strategy_type"] == "trend":
        return (
            trend_filter and closes[-1] > fast
            and params["rsi_min"] <= strength <= params["rsi_max"]
            and momentum3 >= params["momentum3_min"]
            and momentum6 >= params["momentum6_min"]
            and common_filters
        )
    if params["strategy_type"] == "breakout":
        lookback_high = max(closes[-params["breakout_lookback"] - 1:-1])
        return (
            trend_filter
            and closes[-1] > lookback_high * (1.0 + params["breakout_buffer"])
            and params["rsi_min"] <= strength <= params["rsi_max"]
            and momentum3 >= params["momentum3_min"]
            and momentum6 >= params["momentum6_min"]
            and common_filters
        )
    if params["strategy_type"] == "mean_reversion":
        band_window = closes[-params["volatility_period"]:]
        band_mean = sum(band_window) / len(band_window)
        band_std = math.sqrt(sum((x - band_mean) ** 2 for x in band_window) / len(band_window))
        lower_band = band_mean - params["mean_reversion_zscore"] * band_std
        return (
            trend_filter and closes[-1] < lower_band
            and strength <= params["mean_reversion_rsi_max"]
            and common_filters
        )
    previous_fast = ema(closes[:-1], params["ema_fast"])
    return (
        trend_filter and closes[-2] < previous_fast and closes[-1] > fast
        and params["pullback_rsi_min"] <= strength <= params["pullback_rsi_max"]
        and momentum6 >= params["momentum6_min"]
        and common_filters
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
                    max_daily_loss_ratio=0.02, max_consecutive_losses=3,
                    signal_params=None, start_index=0):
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
    signal_params = normalize_signal_params(signal_params)
    if (not isinstance(start_index, int) or isinstance(start_index, bool)
            or start_index < 0 or start_index > len(rows)):
        raise ValueError("invalid backtest start_index")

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
            if i >= start_index and _signal(closes, volumes, signal_params) and balance >= trade_size:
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
            "signal_params": signal_params,
            "start_index": start_index,
        },
        "trade_log": trades,
    }


def run_public_market_backtest(market, days=30, interval_minutes=5,
                               minimum_coverage_ratio=0.80, **kwargs):
    """Fetch public candles and refuse to backtest materially truncated history."""
    from market_data import fetch_closed_ohlcv
    if not isinstance(days, int) or isinstance(days, bool) or days < 1 or days > 365:
        raise ValueError("days must be between 1 and 365")
    if not isinstance(interval_minutes, int) or isinstance(interval_minutes, bool) or interval_minutes < 1:
        raise ValueError("interval_minutes must be positive")
    if (isinstance(minimum_coverage_ratio, bool)
            or not math.isfinite(float(minimum_coverage_ratio))
            or not 0 < float(minimum_coverage_ratio) <= 1):
        raise ValueError("minimum_coverage_ratio must be in (0, 1]")
    candles = fetch_closed_ohlcv(
        market, interval_minutes=interval_minutes,
        lookback_seconds=days * 86400,
    )
    expected_candles = days * 24 * 60 / interval_minutes
    minimum_candles = math.ceil(expected_candles * float(minimum_coverage_ratio))
    if len(candles) < minimum_candles:
        raise ValueError(
            "insufficient public candle history: received " + str(len(candles))
            + ", expected at least " + str(minimum_candles)
        )
    result = backtest_market(candles, market=market, **kwargs)
    result["history_request"] = {
        "days": days, "interval_minutes": interval_minutes,
        "data_source": "Nobitex public OHLCV",
        "expected_candles": expected_candles,
        "minimum_candles": minimum_candles,
        "coverage_ratio": len(candles) / expected_candles,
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
