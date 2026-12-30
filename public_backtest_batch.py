"""Run a bounded public-data backtest batch and emit a compact JSON report."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
from pathlib import Path

from backtest import run_public_market_backtest


DEFAULT_MARKETS = ("btc-rls", "eth-rls", "xrp-rls", "xaut-rls")


def run_batch(markets=DEFAULT_MARKETS, days=90, interval_minutes=60,
              trade_size=10_000_000, output_path=None,
              minimum_coverage_ratio=0.80):
    if not isinstance(days, int) or isinstance(days, bool) or not 1 <= days <= 90:
        raise ValueError("days must be an integer from 1 to 90")
    if (not isinstance(interval_minutes, int) or isinstance(interval_minutes, bool)
            or interval_minutes not in (5, 15, 30, 60, 240, 1440)):
        raise ValueError("unsupported candle interval")
    if isinstance(trade_size, bool) or not math.isfinite(float(trade_size)) or float(trade_size) <= 0:
        raise ValueError("trade_size must be finite and positive")
    if not markets or len(set(markets)) != len(markets):
        raise ValueError("markets must be a non-empty unique collection")
    if (isinstance(minimum_coverage_ratio, bool)
            or not math.isfinite(float(minimum_coverage_ratio))
            or not 0 < float(minimum_coverage_ratio) <= 1):
        raise ValueError("minimum_coverage_ratio must be in (0, 1]")

    expected_candles = days * 24 * 60 / interval_minutes
    minimum_candles = math.ceil(expected_candles * float(minimum_coverage_ratio))
    report = {
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "source": "Nobitex public OHLCV; no API key",
        "days": days,
        "interval_minutes": interval_minutes,
        "trade_size": float(trade_size),
        "expected_candles_per_market": expected_candles,
        "minimum_candles_per_market": minimum_candles,
        "minimum_coverage_ratio": float(minimum_coverage_ratio),
        "markets": {},
    }
    success_count = 0
    for market in markets:
        try:
            result = run_public_market_backtest(
                market, days=days, interval_minutes=interval_minutes,
                trade_size=float(trade_size),
            )
            candle_count = int(result.get("candles") or 0)
            coverage_ratio = candle_count / expected_candles if expected_candles else 0.0
            if candle_count < minimum_candles:
                report["markets"][market] = {
                    "ok": False,
                    "candles": candle_count,
                    "coverage_ratio": coverage_ratio,
                    "error": "truncated OHLCV history: expected at least "
                             + str(minimum_candles) + " candles",
                }
                continue
            report["markets"][market] = {
                "ok": True,
                "candles": candle_count,
                "coverage_ratio": coverage_ratio,
                "trades": result.get("trades"),
                "win_rate": result.get("win_rate"),
                "net_profit": result.get("net_profit"),
                "max_drawdown": result.get("max_drawdown"),
                "profit_factor": result.get("profit_factor"),
                "ending_balance": result.get("ending_balance"),
                "assumptions": result.get("assumptions"),
            }
            success_count += 1
        except Exception as exc:
            report["markets"][market] = {"ok": False, "error": str(exc)[:240]}
    report["successful_markets"] = success_count
    report["requested_markets"] = len(markets)
    if output_path is not None:
        path = Path(output_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(path.suffix + ".tmp")
        temporary.write_text(json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2) + "\n",
                              encoding="utf-8")
        temporary.replace(path)
    return report


def main():
    parser = argparse.ArgumentParser(description="Nobitex public OHLCV paper backtest batch")
    parser.add_argument("--days", type=int, default=90)
    parser.add_argument("--interval", type=int, default=60)
    parser.add_argument("--trade-size", type=float, default=10_000_000)
    parser.add_argument("--output", default="public_backtest_report.json")
    args = parser.parse_args()
    report = run_batch(days=args.days, interval_minutes=args.interval,
                       trade_size=args.trade_size, output_path=args.output)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if report["successful_markets"] == 0:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
