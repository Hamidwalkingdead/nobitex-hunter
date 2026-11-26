"""Walk-forward comparison of fixed, predeclared signal variants.

No parameter is selected automatically. A variant passes only if its untouched
holdout window is profitable with enough trades and bounded drawdown.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
from pathlib import Path

from backtest import backtest_market
from market_data import fetch_closed_ohlcv


STRATEGIES = {
    "baseline": {},
    "momentum_confirmed": {
        "ema_fast": 20, "ema_slow": 50, "rsi_min": 52, "rsi_max": 68,
        "momentum3_min": 0.001, "momentum6_min": 0.002,
        "volume_ratio_min": 1.1, "volatility_min": 0.001, "volatility_max": 0.03,
    },
    "strong_trend": {
        "ema_fast": 20, "ema_slow": 50, "rsi_min": 55, "rsi_max": 68,
        "momentum3_min": 0.002, "momentum6_min": 0.004,
        "volume_ratio_min": 1.2, "volatility_min": 0.001, "volatility_max": 0.03,
    },
    "fast_trend": {
        "ema_fast": 10, "ema_slow": 30, "rsi_min": 52, "rsi_max": 68,
        "momentum3_min": 0.001, "momentum6_min": 0.003,
        "volume_ratio_min": 1.2, "volatility_min": 0.001, "volatility_max": 0.03,
    },
    "slow_trend": {
        "ema_fast": 30, "ema_slow": 100, "rsi_min": 52, "rsi_max": 67,
        "momentum3_min": 0.001, "momentum6_min": 0.003,
        "volume_ratio_min": 1.0, "volatility_min": 0.001, "volatility_max": 0.025,
    },
    "breakout": {
        "strategy_type": "breakout", "ema_fast": 20, "ema_slow": 50,
        "rsi_min": 55, "rsi_max": 80, "momentum3_min": 0.002,
        "momentum6_min": 0.004, "volume_ratio_min": 1.5,
        "volatility_min": 0.001, "volatility_max": 0.04,
        "breakout_lookback": 20, "breakout_buffer": 0.001,
    },
    "mean_reversion": {
        "strategy_type": "mean_reversion", "ema_fast": 50, "ema_slow": 100,
        "mean_reversion_zscore": 1.5, "mean_reversion_rsi_max": 32,
        "volume_ratio_min": 1.0, "volatility_min": 0.001, "volatility_max": 0.03,
    },
    "pullback": {
        "strategy_type": "pullback", "ema_fast": 20, "ema_slow": 50,
        "pullback_rsi_min": 40, "pullback_rsi_max": 60,
        "momentum6_min": 0.001, "volume_ratio_min": 1.0,
        "volatility_min": 0.001, "volatility_max": 0.03,
    },
}


def _metrics(result, evaluated_candles=None):
    return {
        "candles": result["candles"] if evaluated_candles is None else evaluated_candles,
        "trades": result["trades"],
        "win_rate": result["win_rate"],
        "net_profit": result["net_profit"],
        "max_drawdown": result["max_drawdown"],
        "profit_factor": result["profit_factor"],
        "ending_balance": result["ending_balance"],
    }


def run_walk_forward(markets=("btc-rls", "eth-rls", "xrp-rls", "xaut-rls"),
                     days=120, holdout_days=30, interval_minutes=60,
                     initial_balance=100_000_000, trade_size=10_000_000,
                     output_path=None):
    if not isinstance(days, int) or isinstance(days, bool) or not 60 <= days <= 180:
        raise ValueError("days must be an integer from 60 to 180")
    if (not isinstance(holdout_days, int) or isinstance(holdout_days, bool)
            or not 14 <= holdout_days < days):
        raise ValueError("holdout_days must be at least 14 and less than days")
    if not isinstance(interval_minutes, int) or isinstance(interval_minutes, bool) or interval_minutes not in (15, 30, 60, 240):
        raise ValueError("unsupported walk-forward interval")
    if not markets or len(set(markets)) != len(markets):
        raise ValueError("markets must be non-empty and unique")
    if (isinstance(initial_balance, bool) or isinstance(trade_size, bool)
            or not math.isfinite(float(initial_balance)) or not math.isfinite(float(trade_size))
            or float(initial_balance) <= 0 or float(trade_size) <= 0
            or float(trade_size) > float(initial_balance)):
        raise ValueError("invalid walk-forward capital")

    report = {
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "source": "Nobitex public OHLCV; no API key",
        "days": days,
        "holdout_days": holdout_days,
        "interval_minutes": interval_minutes,
        "method": "chronological train/holdout; no random shuffle; predeclared strategy variants",
        "markets": {},
    }
    holdout_seconds = holdout_days * 86400
    min_required = int(days * 24 * 60 / interval_minutes * 0.80)
    for market in markets:
        try:
            candles = fetch_closed_ohlcv(
                market, interval_minutes=interval_minutes,
                lookback_seconds=days * 86400,
            )
            if len(candles) < min_required:
                raise ValueError("insufficient candle history: " + str(len(candles)))
            cutoff = candles[-1]["time"] - holdout_seconds
            split_index = next((i for i, row in enumerate(candles) if row["time"] >= cutoff), len(candles))
            if split_index < 110 or len(candles) - split_index < int(holdout_days * 24 * 60 / interval_minutes * 0.70):
                raise ValueError("insufficient train or holdout candles")
            market_result = {
                "ok": True,
                "candles": len(candles),
                "train_candles": split_index,
                "holdout_candles": len(candles) - split_index,
                "train_end": candles[split_index - 1]["time"],
                "holdout_start": candles[split_index]["time"],
                "strategies": {},
            }
            for name, params in STRATEGIES.items():
                train = backtest_market(
                    candles[:split_index], market=market,
                    initial_balance=initial_balance, trade_size=trade_size,
                    signal_params=params,
                )
                holdout = backtest_market(
                    candles, market=market, initial_balance=initial_balance,
                    trade_size=trade_size, signal_params=params,
                    start_index=split_index,
                )
                tm = _metrics(train, split_index)
                hm = _metrics(holdout, len(candles) - split_index)
                train_pass = (
                    tm["trades"] >= 5 and tm["net_profit"] > 0
                    and (tm["profit_factor"] is None or tm["profit_factor"] > 1)
                    and tm["max_drawdown"] <= 0.02
                )
                passed = (
                    train_pass and hm["trades"] >= 5 and hm["net_profit"] > 0
                    and (hm["profit_factor"] is None or hm["profit_factor"] > 1)
                    and hm["max_drawdown"] <= 0.02
                )
                market_result["strategies"][name] = {
                    "signal_params": params or "baseline_defaults",
                    "train": tm,
                    "train_pass": train_pass,
                    "holdout": hm,
                    "holdout_pass": passed,
                }
            market_result["holdout_pass_count"] = sum(
                1 for item in market_result["strategies"].values() if item["holdout_pass"]
            )
            report["markets"][market] = market_result
        except Exception as exc:
            report["markets"][market] = {"ok": False, "error": str(exc)[:240]}

    valid_markets = [m for m in report["markets"].values() if m.get("ok")]
    report["successful_markets"] = len(valid_markets)
    report["robust_holdout_passes"] = sum(m["holdout_pass_count"] for m in valid_markets)
    strategy_names = tuple(STRATEGIES)
    report["strategy_market_pass_counts"] = {
        name: sum(1 for market in valid_markets
                  if market["strategies"][name]["holdout_pass"])
        for name in strategy_names
    }
    report["robust_strategy_passes"] = sum(
        1 for count in report["strategy_market_pass_counts"].values() if count >= 3
    )
    report["decision"] = "REQUIRES_REVIEW" if report["robust_strategy_passes"] else "RESEARCH_ONLY_NO_GO"
    if output_path is not None:
        path = Path(output_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(path.suffix + ".tmp")
        temporary.write_text(json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2) + "\n",
                              encoding="utf-8")
        temporary.replace(path)
    return report


def main():
    parser = argparse.ArgumentParser(description="Nobitex walk-forward strategy research")
    parser.add_argument("--days", type=int, default=120)
    parser.add_argument("--holdout-days", type=int, default=30)
    parser.add_argument("--interval", type=int, default=60)
    parser.add_argument("--output", default="walk_forward_report.json")
    args = parser.parse_args()
    report = run_walk_forward(days=args.days, holdout_days=args.holdout_days,
                              interval_minutes=args.interval, output_path=args.output)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if report["successful_markets"] == 0:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
