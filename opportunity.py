"""Deterministic opportunity scoring. No network access and no order execution."""
from __future__ import annotations
import statistics
from engine_core import ema, rsi_wilder, spread_fraction, book_notional, round_trip_pnl


def evaluate_opportunity(closes, volumes, bid, ask, bids, asks, trade_notional,
                         buy_fee=0.0025, sell_fee=0.0025,
                         buy_slippage=0.0005, sell_slippage=0.0005,
                         take_profit=0.012, max_spread=0.003,
                         depth_band=0.003, min_net_return=0.002):
    if len(closes) < 55 or len(volumes) < 20:
        raise ValueError("insufficient candle history")
    if trade_notional <= 0:
        raise ValueError("trade_notional must be positive")
    closes = [float(x) for x in closes]
    volumes = [float(x) for x in volumes]
    if any(x <= 0 for x in closes) or any(x < 0 for x in volumes):
        raise ValueError("invalid candle values")

    spread = spread_fraction(bid, ask)
    e20, e50 = ema(closes, 20), ema(closes, 50)
    strength = rsi_wilder(closes, 14)
    momentum_3 = closes[-1] / closes[-4] - 1.0
    momentum_6 = closes[-1] / closes[-7] - 1.0

    recent_volume = statistics.mean(volumes[-3:])
    baseline_volume = statistics.median(volumes[-20:])
    volume_ratio = recent_volume / baseline_volume if baseline_volume > 0 else 0.0

    returns = [closes[i] / closes[i - 1] - 1.0 for i in range(len(closes) - 20, len(closes))]
    volatility = statistics.pstdev(returns) if len(returns) > 1 else 0.0

    bid_depth = book_notional(bids, min_price=float(bid) * (1.0 - depth_band))
    ask_depth = book_notional(asks, max_price=float(ask) * (1.0 + depth_band))
    min_depth = trade_notional * 2.0
    projected_exit_bid = float(ask) * (1.0 + take_profit) * (1.0 - spread)
    economics = round_trip_pnl(
        trade_notional, float(ask), projected_exit_bid,
        buy_fee, sell_fee, buy_slippage, sell_slippage
    )

    score = 0.0
    if e20 > e50:
        score += 20
    if closes[-1] > e20:
        score += 10
    if 50 <= strength <= 65:
        score += 10
    elif 65 < strength <= 68:
        score += 6
    if momentum_3 > 0:
        score += 10
    if momentum_6 > 0:
        score += 10
    if volume_ratio >= 1.5:
        score += 10
    elif volume_ratio >= 1.0:
        score += 6
    if spread <= max_spread * 0.5:
        score += 10
    elif spread <= max_spread:
        score += 5
    if bid_depth >= min_depth * 5 and ask_depth >= min_depth * 5:
        score += 10
    elif bid_depth >= min_depth and ask_depth >= min_depth:
        score += 5
    if 0.001 <= volatility <= 0.02:
        score += 5
    if economics["net_return"] >= min_net_return:
        score += 5

    reasons = []
    if e20 <= e50:
        reasons.append("trend_not_up")
    if closes[-1] <= e20:
        reasons.append("price_below_ema20")
    if not 50 <= strength <= 68:
        reasons.append("rsi_out_of_range")
    if spread > max_spread:
        reasons.append("spread_too_wide")
    if bid_depth < min_depth or ask_depth < min_depth:
        reasons.append("insufficient_orderbook_depth")
    if economics["net_return"] < min_net_return:
        reasons.append("net_edge_too_small")

    return {
        "score": round(score, 2),
        "eligible": not reasons and score >= 65,
        "reasons": reasons,
        "ema20": e20,
        "ema50": e50,
        "rsi": strength,
        "momentum_3": momentum_3,
        "momentum_6": momentum_6,
        "volume_ratio": volume_ratio,
        "volatility": volatility,
        "spread": spread,
        "bid_depth": bid_depth,
        "ask_depth": ask_depth,
        "expected_net_return": economics["net_return"],
        "expected_net_profit": economics["net_profit"],
    }
