"""Short-term volatility breakout filter for Nobitex 5-minute spot markets."""
from __future__ import annotations
import math
import statistics


def evaluate_volatility_breakout(candles, lookback=20, volume_window=20,
                                 min_atr_pct=0.0015, max_atr_pct=0.035,
                                 min_expansion=1.10, min_volume_ratio=1.35):
    """Require a confirmed close above the prior range plus expanding ATR/volume.

    Uses only completed candles. The current candle is the last row and must
    already be closed by the caller. Returns transparent metrics and reasons.
    """
    if not isinstance(candles, list) or len(candles) < max(lookback, volume_window) + 2:
        raise ValueError("insufficient candles for volatility breakout")
    rows = []
    for candle in candles:
        try:
            row = {key: float(candle[key]) for key in ("open", "high", "low", "close", "volume")}
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("malformed OHLCV candle") from exc
        if not all(math.isfinite(v) for v in row.values()):
            raise ValueError("non-finite OHLCV candle")
        if min(row["open"], row["high"], row["low"], row["close"]) <= 0 or row["volume"] < 0:
            raise ValueError("invalid OHLCV candle")
        if row["high"] < max(row["open"], row["close"], row["low"]) or row["low"] > min(row["open"], row["close"], row["high"]):
            raise ValueError("inconsistent OHLCV candle")
        rows.append(row)

    current = rows[-1]
    previous = rows[-lookback-1:-1]
    prior_high = max(row["high"] for row in previous)
    prior_low = min(row["low"] for row in previous)
    tr = []
    for i in range(1, len(rows)):
        cur, prev = rows[i], rows[i-1]
        tr.append(max(cur["high"] - cur["low"],
                      abs(cur["high"] - prev["close"]),
                      abs(cur["low"] - prev["close"])))
    short_atr = statistics.mean(tr[-5:])
    long_atr = statistics.mean(tr[-20:])
    atr_pct = long_atr / current["close"]
    expansion = short_atr / long_atr if long_atr > 0 else 0.0
    baseline = statistics.median(row["volume"] for row in rows[-volume_window-1:-1])
    volume_ratio = current["volume"] / baseline if baseline > 0 else 0.0

    reasons = []
    if current["close"] <= prior_high:
        reasons.append("no_confirmed_range_breakout")
    if current["close"] <= current["open"]:
        reasons.append("breakout_candle_not_bullish")
    if not min_atr_pct <= atr_pct <= max_atr_pct:
        reasons.append("atr_outside_tradeable_band")
    if expansion < min_expansion:
        reasons.append("volatility_not_expanding")
    if volume_ratio < min_volume_ratio:
        reasons.append("volume_confirmation_missing")

    return {
        "eligible": not reasons,
        "score": round(min(100.0, max(0.0,
            (20 if current["close"] > prior_high else 0)
            + (20 if current["close"] > current["open"] else 0)
            + min(25.0, max(0.0, (expansion - 1.0) * 50.0))
            + min(25.0, max(0.0, (volume_ratio - 1.0) * 25.0))
            + (10 if min_atr_pct <= atr_pct <= max_atr_pct else 0)
        )), 2),
        "prior_range_high": prior_high,
        "prior_range_low": prior_low,
        "atr_pct": atr_pct,
        "atr_expansion": expansion,
        "volume_ratio": volume_ratio,
        "reasons": reasons,
        "strategy": "5m_confirmed_volatility_breakout",
    }
