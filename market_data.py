"""Public, read-only Nobitex market-data adapter for paper trading.

No credentials, private endpoints, or order placement are used.
"""
from __future__ import annotations
import json
import time
import urllib.parse
import urllib.request

BASE_URL = "https://apiv2.nobitex.ir"
USER_AGENT = "Nobitex-Paper-Hunter/2.0"


def _number(value, default=None):
    try:
        result = float(value)
        if result != result or result in (float("inf"), float("-inf")):
            return default
        return result
    except (TypeError, ValueError):
        return default


def normalize_stats(payload):
    if not isinstance(payload, dict) or payload.get("status") != "ok":
        raise ValueError("invalid market stats response")
    raw = payload.get("stats")
    if not isinstance(raw, dict):
        raise ValueError("market stats missing")
    result = {}
    for market, row in raw.items():
        if not market.endswith("-rls") or not isinstance(row, dict):
            continue
        bid = _number(row.get("bestBuy"), 0)
        ask = _number(row.get("bestSell"), 0)
        volume = _number(row.get("volumeDst"), 0)
        if bid <= 0 or ask < bid or volume <= 0:
            continue
        result[market] = {
            "market": market,
            "bid": bid,
            "ask": ask,
            "spread": (ask - bid) / ask,
            "volume_dst": volume,
            "is_closed": bool(row.get("isClosed", False)),
            "latest": _number(row.get("latest"), 0),
        }
    return result


def select_candidates(markets, limit=15, max_spread=0.004, min_volume=0):
    if limit < 1:
        raise ValueError("limit must be positive")
    eligible = [
        row for row in markets.values()
        if not row["is_closed"]
        and row["spread"] <= max_spread
        and row["volume_dst"] >= min_volume
    ]
    return sorted(eligible, key=lambda row: row["volume_dst"], reverse=True)[:limit]


def symbol_for_market(market):
    if not market.endswith("-rls"):
        raise ValueError("only RLS spot markets are supported")
    coin = market[:-4]
    if not coin or not coin.isalnum():
        raise ValueError("invalid market symbol")
    return coin.upper() + "IRT"


def _get_json(path, params=None, timeout=20):
    url = BASE_URL + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read().decode("utf-8")
    return json.loads(raw)


def fetch_all_stats():
    return normalize_stats(_get_json("/market/stats", {"dstCurrency": "rls"}))


def fetch_all_orderbooks(max_age_seconds=30, now_ms=None):
    """Fetch all public order books in one request; return normalized market keys."""
    payload = _get_json("/v3/orderbook/all")
    if not isinstance(payload, dict) or payload.get("status") != "ok":
        raise ValueError("invalid all-orderbooks response")
    now_ms = int(time.time() * 1000) if now_ms is None else int(now_ms)
    result = {}
    for symbol, row in payload.items():
        if symbol in ("status", "message", "code") or not isinstance(row, dict):
            continue
        if not symbol.endswith("IRT"):
            continue
        bids, asks = row.get("bids"), row.get("asks")
        stamp = _number(row.get("lastUpdate"), 0)
        if not isinstance(bids, list) or not isinstance(asks, list) or not bids or not asks:
            continue
        if stamp <= 0 or now_ms - stamp > max_age_seconds * 1000 or stamp > now_ms + 5000:
            continue
        market = symbol[:-3].lower() + "-rls"
        result[market] = {"bids": bids, "asks": asks, "last_update": int(stamp)}
    return result


def fetch_orderbook(market, max_age_seconds=30, now_ms=None):
    symbol = symbol_for_market(market)
    payload = _get_json("/v3/orderbook/" + symbol)
    if payload.get("status") != "ok":
        raise ValueError("invalid orderbook response for " + market)
    bids, asks = payload.get("bids"), payload.get("asks")
    if not isinstance(bids, list) or not isinstance(asks, list) or not bids or not asks:
        raise ValueError("empty orderbook for " + market)
    stamp = _number(payload.get("lastUpdate"), 0)
    now_ms = int(time.time() * 1000) if now_ms is None else int(now_ms)
    if stamp <= 0 or now_ms - stamp > max_age_seconds * 1000 or stamp > now_ms + 5000:
        raise ValueError("stale orderbook for " + market)
    return {"bids": bids, "asks": asks, "last_update": int(stamp)}


def fetch_closed_ohlcv(market, interval_minutes=5, lookback_seconds=86400, now=None):
    now = time.time() if now is None else float(now)
    if interval_minutes < 1 or lookback_seconds <= 0:
        raise ValueError("invalid candle request range")
    payload = _get_json("/market/udf/history", {
        "symbol": symbol_for_market(market),
        "resolution": str(interval_minutes),
        "from": int(now - lookback_seconds),
        "to": int(now),
    })
    if payload.get("s") != "ok":
        raise ValueError("candle history unavailable for " + market + ": " + str(payload.get("s")))
    names = ("t", "o", "h", "l", "c", "v")
    arrays = [payload.get(name) for name in names]
    if any(not isinstance(values, list) for values in arrays):
        raise ValueError("malformed OHLCV arrays for " + market)
    if len({len(values) for values in arrays}) != 1:
        raise ValueError("OHLCV array length mismatch for " + market)

    rows = []
    for values in zip(*arrays):
        stamp, opn, high, low, close, volume = values
        stamp = int(stamp)
        opn, high, low, close, volume = map(float, (opn, high, low, close, volume))
        if stamp + interval_minutes * 60 > now:
            continue
        if min(opn, high, low, close) <= 0 or volume < 0:
            raise ValueError("invalid OHLCV value for " + market)
        if high < max(opn, close, low) or low > min(opn, close, high):
            raise ValueError("inconsistent OHLC values for " + market)
        rows.append({"time": stamp, "open": opn, "high": high,
                     "low": low, "close": close, "volume": volume})
    rows.sort(key=lambda row: row["time"])
    if len({row["time"] for row in rows}) != len(rows):
        raise ValueError("duplicate candle timestamps for " + market)
    return rows


def fetch_closed_candles(market, interval_minutes=5, lookback_seconds=86400, now=None):
    return [row["close"] for row in fetch_closed_ohlcv(
        market, interval_minutes, lookback_seconds, now
    )]
