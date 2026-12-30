"""Public, read-only Nobitex adapter with validated closed-candle history for paper trading.

No credentials, private endpoints, or order placement are used.
"""
from __future__ import annotations
import json
import math
import time
import urllib.parse
import urllib.request

BASE_URL = "https://apiv2.nobitex.ir"
USER_AGENT = "Nobitex-Paper-Hunter/2.0"


def _number(value, default=None):
    try:
        result = float(value)
        if not math.isfinite(result):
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
    """Fetch all closed OHLCV candles using bounded UDF time windows.

    Nobitex UDF responses are capped; requests are paginated in 400-candle
    windows so a 30-day hourly backtest does not silently replay only the
    newest ~500 candles.
    """
    now = time.time() if now is None else float(now)
    try:
        lookback_seconds = float(lookback_seconds)
    except (TypeError, ValueError) as exc:
        raise ValueError("invalid candle lookback") from exc
    if (not isinstance(interval_minutes, int) or isinstance(interval_minutes, bool)
            or interval_minutes < 1 or not math.isfinite(now)
            or not math.isfinite(lookback_seconds) or lookback_seconds <= 0):
        raise ValueError("invalid candle request range")

    interval_seconds = interval_minutes * 60
    end_time = int(now)
    start_time = int(math.floor((now - lookback_seconds) / interval_seconds) * interval_seconds)
    chunk_seconds = interval_seconds * 400
    request_count = max(1, math.ceil((end_time - start_time) / chunk_seconds))
    if request_count > 100:
        raise ValueError("candle request requires more than 100 pages")

    rows_by_time = {}
    cursor = start_time
    while cursor < end_time:
        chunk_end = min(end_time, cursor + chunk_seconds)
        payload = _get_json("/market/udf/history", {
            "symbol": symbol_for_market(market),
            "resolution": str(interval_minutes),
            "from": cursor,
            "to": chunk_end,
        })
        status = payload.get("s")
        if status == "no_data":
            cursor = chunk_end
            continue
        if status != "ok":
            raise ValueError("candle history unavailable for " + market + ": " + str(status))
        names = ("t", "o", "h", "l", "c", "v")
        arrays = [payload.get(name) for name in names]
        if any(not isinstance(values, list) for values in arrays):
            raise ValueError("malformed OHLCV arrays for " + market)
        if len({len(values) for values in arrays}) != 1:
            raise ValueError("OHLCV array length mismatch for " + market)

        for values in zip(*arrays):
            raw_stamp, opn, high, low, close, volume = values
            if isinstance(raw_stamp, bool):
                raise ValueError("invalid candle timestamp for " + market)
            stamp_number = float(raw_stamp)
            if not math.isfinite(stamp_number) or not stamp_number.is_integer():
                raise ValueError("invalid candle timestamp for " + market)
            stamp = int(stamp_number)
            if stamp < cursor - interval_seconds or stamp > chunk_end:
                raise ValueError("OHLCV response outside requested page for " + market)
            # Use half-open pages; a boundary candle belongs to the next page.
            if stamp < cursor or stamp >= chunk_end:
                continue
            opn, high, low, close, volume = map(float, (opn, high, low, close, volume))
            if not all(math.isfinite(value) for value in (opn, high, low, close, volume)):
                raise ValueError("non-finite OHLCV value for " + market)
            if stamp + interval_seconds > now:
                continue
            if min(opn, high, low, close) <= 0 or volume < 0:
                raise ValueError("invalid OHLCV value for " + market)
            if high < max(opn, close, low) or low > min(opn, close, high):
                raise ValueError("inconsistent OHLC values for " + market)
            row = {"time": stamp, "open": opn, "high": high,
                   "low": low, "close": close, "volume": volume}
            if stamp in rows_by_time:
                if rows_by_time[stamp] != row:
                    raise ValueError("conflicting duplicate candle timestamp for " + market)
                raise ValueError("duplicate candle timestamp for " + market)
            rows_by_time[stamp] = row
        cursor = chunk_end

    return [rows_by_time[stamp] for stamp in sorted(rows_by_time)]


def fetch_closed_candles(market, interval_minutes=5, lookback_seconds=86400, now=None):
    return [row["close"] for row in fetch_closed_ohlcv(
        market, interval_minutes, lookback_seconds, now
    )]


def fetch_position_quotes(positions, max_age_seconds=30, now_ms=None):
    """Fetch fresh executable bid/ask quotes for every open position, independent of scan top-N."""
    now_ms = int(time.time() * 1000) if now_ms is None else int(now_ms)
    markets = sorted({str(p.get("market", "")) for p in positions if p.get("market")})
    if not markets:
        return {"quotes": {}, "errors": [], "bulk_market_count": 0,
                "fallback_markets": [], "mode": "POSITION_QUOTES_READ_ONLY"}

    try:
        books = fetch_all_orderbooks(max_age_seconds=max_age_seconds, now_ms=now_ms)
        bulk_error = None
    except Exception as exc:
        books = {}
        bulk_error = str(exc)[:180]

    quotes, errors, fallback = {}, [], []
    for market in markets:
        book = books.get(market)
        source = "bulk_all"
        if book is None:
            fallback.append(market)
            source = "single_market_fallback"
            try:
                book = fetch_orderbook(market, max_age_seconds=max_age_seconds, now_ms=now_ms)
            except Exception as exc:
                errors.append({"market": market, "error": str(exc)[:180]})
                continue
        try:
            bid = float(book["bids"][0][0])
            ask = float(book["asks"][0][0])
            stamp = int(book["last_update"])
            age_ms = now_ms - stamp
            if not all(math.isfinite(value) for value in (bid, ask)):
                raise ValueError("non-finite executable quote")
            if bid <= 0 or ask < bid or stamp <= 0 or age_ms < -5000 or age_ms > max_age_seconds * 1000:
                raise ValueError("invalid or stale executable quote")
            quotes[market] = {
                "bid": bid, "ask": ask, "last_update": stamp,
                "source": source,
            }
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            errors.append({"market": market, "error": str(exc)[:180]})

    if bulk_error:
        errors.insert(0, {"market": "*", "error": "bulk_orderbook: " + bulk_error})
    return {
        "quotes": quotes,
        "errors": errors,
        "bulk_market_count": len(books),
        "fallback_markets": fallback,
        "mode": "POSITION_QUOTES_READ_ONLY",
    }
