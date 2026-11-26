"""Read-only multi-market opportunity scanner for Nobitex paper trading."""
from __future__ import annotations
import json
import argparse
import math
import time
from engine_core import net_exit_price, spread_fraction
from market_data import fetch_all_stats, fetch_all_orderbooks, fetch_orderbook, fetch_closed_ohlcv, select_candidates
from opportunity import evaluate_opportunity


def scan_once(trade_notional=10_000_000, top_n=15, max_spread=0.004,
              buy_fee=0.0025, sell_fee=0.0025,
              buy_slippage=0.0005, sell_slippage=0.0005,
              take_profit=0.012, min_net_return=0.002,
              max_candle_age_seconds=900):
    max_candle_age_seconds = float(max_candle_age_seconds)
    if not math.isfinite(max_candle_age_seconds) or max_candle_age_seconds <= 0:
        raise ValueError("max_candle_age_seconds must be finite and positive")
    markets = fetch_all_stats()
    prices = {
        name: {"bid": row["bid"], "ask": row["ask"], "spread": row["spread"]}
        for name, row in markets.items()
    }
    candidates = select_candidates(markets, limit=top_n, max_spread=max_spread)
    try:
        all_books = fetch_all_orderbooks()
        bulk_book_error = None
    except Exception as exc:
        all_books = {}
        bulk_book_error = str(exc)[:180]
    ranked = []
    errors = []
    fallback_markets = []

    for row in candidates:
        market = row["market"]
        try:
            book = all_books.get(market)
            if book is None:
                # Per-market fallback keeps one unavailable symbol from blocking the scan.
                fallback_markets.append(market)
                book = fetch_orderbook(market)
                book_source = "single_market_fallback"
            else:
                book_source = "bulk_all"
            if not book["bids"] or not book["asks"]:
                raise ValueError("empty orderbook")
            best_bid = float(book["bids"][0][0])
            best_ask = float(book["asks"][0][0])
            candles = fetch_closed_ohlcv(market, interval_minutes=5)
            if not candles:
                raise ValueError("no closed candles available")
            latest_close_time = float(candles[-1]["time"]) + 5 * 60
            now_seconds = time.time()
            candle_age_seconds = now_seconds - latest_close_time
            if (not math.isfinite(latest_close_time) or not math.isfinite(now_seconds)
                    or candle_age_seconds < -5
                    or candle_age_seconds > max_candle_age_seconds):
                raise ValueError("stale or future candle history")
            closes = [c["close"] for c in candles]
            volumes = [c["volume"] for c in candles]
            spread_now = spread_fraction(best_bid, best_ask)
            required_exit_bid = net_exit_price(
                best_ask, take_profit, buy_fee, sell_fee,
                buy_slippage, sell_slippage,
            )
            gross_take_profit = required_exit_bid / (best_ask * (1.0 - spread_now)) - 1.0
            if not math.isfinite(gross_take_profit) or gross_take_profit <= 0:
                raise ValueError("invalid gross price target for requested net return")
            result = evaluate_opportunity(
                closes, volumes, best_bid, best_ask,
                book["bids"], book["asks"], trade_notional,
                buy_fee=buy_fee, sell_fee=sell_fee,
                buy_slippage=buy_slippage, sell_slippage=sell_slippage,
                take_profit=gross_take_profit, max_spread=max_spread,
                min_net_return=min_net_return
            )
            ranked.append({
                "market": market,
                "orderbook_source": book_source,
                "volume_dst": row["volume_dst"],
                "score": result["score"],
                "eligible": result["eligible"],
                "reasons": result["reasons"],
                "bid": best_bid,
                "ask": best_ask,
                "spread": result["spread"],
                "rsi": result["rsi"],
                "momentum_3": result["momentum_3"],
                "momentum_6": result["momentum_6"],
                "volume_ratio": result["volume_ratio"],
                "volatility": result["volatility"],
                "bid_depth": result["bid_depth"],
                "ask_depth": result["ask_depth"],
                "expected_net_return": result["expected_net_return"],
                "expected_net_profit": result["expected_net_profit"],
                "candle_count": len(candles),
                "signal_candle_time": int(candles[-1]["time"]),
                "candle_age_seconds": max(0.0, candle_age_seconds),
            })
        except Exception as exc:
            errors.append({"market": market, "error": str(exc)[:180]})

    ranked.sort(key=lambda item: (item["eligible"], item["score"], item["volume_dst"]), reverse=True)
    return {
        "market_count": len(markets),
        "candidate_count": len(candidates),
        "ranked": ranked,
        "eligible_count": sum(1 for item in ranked if item["eligible"]),
        "errors": errors,
        "bulk_orderbook_error": bulk_book_error,
        "bulk_orderbook_market_count": len(all_books),
        "fallback_markets": fallback_markets,
        "orderbook_source": "bulk_all_with_per_market_fallback",
        "prices": prices,
        "mode": "READ_ONLY_PAPER_SCAN",
    }


def main():
    parser = argparse.ArgumentParser(description="Read-only Nobitex opportunity scanner")
    parser.add_argument("--trade-size", type=float, default=10_000_000)
    parser.add_argument("--top", type=int, default=15)
    parser.add_argument("--max-spread", type=float, default=0.004)
    parser.add_argument("--min-net-return", type=float, default=0.002)
    args = parser.parse_args()
    if args.trade_size <= 0 or args.top < 1:
        parser.error("trade-size and top must be positive")
    result = scan_once(
        trade_notional=args.trade_size,
        top_n=args.top,
        max_spread=args.max_spread,
        min_net_return=args.min_net_return,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
