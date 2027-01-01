"""One-shot paper-only engine cycle joining monitor, scan, fills and ledger.

This module is deliberately not a daemon. It performs one cycle when called.
Entry targets are stored per position after rechecking the expected net edge against depth-weighted fills.
It uses public market data only and never submits exchange orders.
"""
from __future__ import annotations

import fcntl
import math
import os
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from engine_core import round_trip_pnl
from execution_model import simulate_market_fill
from market_data import fetch_all_orderbooks, fetch_orderbook
from paper_execution import record_paper_fill
from paper_ledger import read_paper_events, rebuild_state, reconcile_ledger, validate_ledger_paths
from risk_controls import evaluate_entry_risk
from scanner import scan_once


def _finite_positive(value, label):
    if isinstance(value, bool):
        raise ValueError(label + " must not be boolean")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(label + " must be numeric") from exc
    if not math.isfinite(number) or number <= 0:
        raise ValueError(label + " must be finite and positive")
    return number


def _book_for(market, books):
    book = books.get(market)
    if book is not None:
        return book
    return fetch_orderbook(market)


def _risk_inputs(state, events):
    positions = [
        {"market": market, "amount": float(position["entry_notional"]) + float(position["entry_fee"])}
        for market, position in state["positions"].items()
    ]
    trades = [
        {
            "action": event["action"],
            "market": event["market"],
            "time": event["time"],
            "net_profit": event.get("realized_pnl", 0.0),
        }
        for event in events if event.get("action") == "SELL"
    ]
    return {"balance": state["cash_balance"], "positions": positions}, trades


def _run_paper_engine_cycle(
    events_path,
    snapshot_path,
    initial_balance=100_000_000,
    trade_size=10_000_000,
    top_n=15,
    max_spread=0.004,
    min_net_return=0.002,
    take_profit=0.012,
    buy_fee_rate=0.0025,
    sell_fee_rate=0.0025,
    max_slippage_rate=0.005,
    estimated_slippage_rate=0.0005,
    stop_net_return=-0.02,
    take_net_return=0.012,
    max_hold_seconds=10800,
    max_open_positions=5,
    max_total_exposure_ratio=0.50,
    max_daily_loss_ratio=0.02,
    max_consecutive_losses=3,
    cooldown_minutes=30,
):
    """Run one full paper cycle; all writes go only to the supplied v2 paths."""
    initial_balance = _finite_positive(initial_balance, "initial_balance")
    trade_size = _finite_positive(trade_size, "trade_size")
    if not isinstance(top_n, int) or isinstance(top_n, bool) or top_n < 1:
        raise ValueError("top_n must be a positive integer")
    if not isinstance(max_open_positions, int) or isinstance(max_open_positions, bool) or max_open_positions < 1:
        raise ValueError("max_open_positions must be a positive integer")
    if isinstance(max_hold_seconds, bool):
        raise ValueError("max_hold_seconds must not be boolean")
    try:
        stop_net_return = float(stop_net_return)
        take_net_return = float(take_net_return)
        max_hold_seconds = float(max_hold_seconds)
        estimated_slippage_rate = float(estimated_slippage_rate)
        max_slippage_rate = float(max_slippage_rate)
        buy_fee_rate = float(buy_fee_rate)
        sell_fee_rate = float(sell_fee_rate)
    except (TypeError, ValueError) as exc:
        raise ValueError("invalid exit or slippage thresholds") from exc
    if (not math.isfinite(stop_net_return) or not math.isfinite(take_net_return)
            or not math.isfinite(max_hold_seconds) or not math.isfinite(estimated_slippage_rate)
            or stop_net_return <= -1 or stop_net_return >= 0 or take_net_return <= 0
            or max_hold_seconds <= 0 or not 0 <= estimated_slippage_rate < 1
            or not 0 <= max_slippage_rate < 1
            or not 0 <= buy_fee_rate < 1 or not 0 <= sell_fee_rate < 1):
        raise ValueError("invalid exit, fee or slippage thresholds")

    reconcile_ledger(events_path, snapshot_path, initial_balance)
    events = read_paper_events(events_path)
    state = rebuild_state(initial_balance, events)
    now_dt = datetime.now().astimezone()
    now_ms = int(time.time() * 1000)
    errors = []
    exit_decisions = []
    exit_fills = []
    entry_fills = []
    entry_rejections = []
    entry_block_reasons = []

    try:
        books = fetch_all_orderbooks()
        bulk_book_error = None
    except Exception as exc:
        books = {}
        bulk_book_error = str(exc)[:180]

    # Existing positions are evaluated first; a missing or unexecutable quote
    # blocks all new entries, but does not stop other positions being checked.
    for market, position in list(state["positions"].items()):
        try:
            book = _book_for(market, books)
            fill = simulate_market_fill(
                book, "SELL", market, quantity=position["quantity"],
                fee_rate=sell_fee_rate, max_slippage_rate=max_slippage_rate,
                now_ms=int(time.time() * 1000),
            )
            entry_cost = float(position["entry_notional"]) + float(position["entry_fee"])
            net_profit = fill["notional"] - fill["fee"] - entry_cost
            net_return = net_profit / entry_cost
            opened = datetime.fromisoformat(position["opened_at"].replace("Z", "+00:00"))
            if opened.tzinfo is None:
                raise ValueError("position open time is missing timezone")
            age_seconds = max(0.0, now_dt.timestamp() - opened.timestamp())
            reason = "hold"
            position_stop = float(position.get("stop_net_return", stop_net_return))
            position_take = float(position.get("take_net_return", take_net_return))
            if net_return <= position_stop:
                reason = "net_stop_loss"
            elif net_return >= position_take:
                reason = "net_take_profit"
            elif age_seconds >= max_hold_seconds:
                reason = "max_holding_time"
            exit_decisions.append({
                "market": market, "action": "EXIT" if reason != "hold" else "HOLD",
                "reason": reason, "net_profit": net_profit,
                "net_return": net_return, "age_seconds": age_seconds,
                "book_age_seconds": fill["book_age_seconds"],
            })
            if reason != "hold":
                recorded = record_paper_fill(
                    book, "SELL", market,
                    event_id="SELL:" + market + ":" + str(fill["book_timestamp"]),
                    event_time=datetime.now().astimezone().isoformat(),
                    events_path=events_path, snapshot_path=snapshot_path,
                    initial_balance=initial_balance,
                    quantity=position["quantity"], fee_rate=sell_fee_rate,
                    max_slippage_rate=max_slippage_rate, now_ms=int(time.time() * 1000),
                )
                state = recorded["state"]
                exit_fills.append({
                    "market": market, "reason": reason,
                    "fill": recorded["fill"],
                    "duplicate_event": recorded["duplicate_event"],
                })
        except Exception as exc:
            entry_block_reasons.append("open_position_quote_or_exit_unavailable")
            errors.append({"market": market, "stage": "position_monitor", "error": str(exc)[:180]})

    try:
        scan = scan_once(
            trade_notional=trade_size, top_n=top_n, max_spread=max_spread,
            buy_fee=buy_fee_rate, sell_fee=sell_fee_rate,
            buy_slippage=estimated_slippage_rate, sell_slippage=estimated_slippage_rate,
            take_profit=take_profit, min_net_return=min_net_return,
        )
    except Exception as exc:
        return {
            "mode": "PAPER_ONLY_ONE_SHOT_CYCLE",
            "fatal_error": "market_scanner_failed",
            "error": str(exc)[:180],
            "state": state,
            "exit_decisions": exit_decisions,
            "exit_fills": exit_fills,
            "entry_fills": [],
            "entry_rejections": [],
            "orders_submitted": 0,
            "ledger_written": any(not row["duplicate_event"] for row in exit_fills),
        }

    for candidate in scan["ranked"]:
        if not candidate.get("eligible"):
            continue
        if entry_block_reasons:
            entry_rejections.append({
                "market": candidate["market"],
                "reasons": list(dict.fromkeys(entry_block_reasons)),
            })
            continue

        reconcile_ledger(events_path, snapshot_path, initial_balance)
        events = read_paper_events(events_path)
        state = rebuild_state(initial_balance, events)
        risk_state, trades = _risk_inputs(state, events)
        risk_trade_size = trade_size * (1.0 + buy_fee_rate)
        risk = evaluate_entry_risk(
            risk_state, trades, candidate["market"], risk_trade_size,
            initial_balance=initial_balance,
            max_open_positions=max_open_positions,
            max_total_exposure_ratio=max_total_exposure_ratio,
            max_daily_loss_ratio=max_daily_loss_ratio,
            max_consecutive_losses=max_consecutive_losses,
            cooldown_minutes=cooldown_minutes,
            now=datetime.now().astimezone(),
        )
        if not risk["allowed"]:
            entry_rejections.append({
                "market": candidate["market"], "reasons": risk["reasons"],
            })
            continue

        try:
            market = candidate["market"]
            book = _book_for(market, books)
            candle_time = candidate.get("signal_candle_time")
            if not isinstance(candle_time, int) or isinstance(candle_time, bool):
                raise ValueError("scanner did not provide a valid signal candle timestamp")
            actual_buy_fill = simulate_market_fill(
                book, "BUY", market, quote_notional=trade_size,
                fee_rate=buy_fee_rate, max_slippage_rate=max_slippage_rate,
                now_ms=int(time.time() * 1000),
            )
            spread = (actual_buy_fill["best_ask"] - actual_buy_fill["best_bid"]) / actual_buy_fill["best_ask"]
            projected_exit_bid = actual_buy_fill["best_ask"] * (1.0 + take_profit) * (1.0 - spread)
            actual_edge = round_trip_pnl(
                trade_size, actual_buy_fill["price"], projected_exit_bid,
                buy_fee_rate, sell_fee_rate, 0.0, estimated_slippage_rate,
            )
            if actual_edge["net_return"] < min_net_return:
                raise ValueError("actual depth-weighted entry leaves insufficient net edge")
            recorded = record_paper_fill(
                book, "BUY", market,
                event_id="BUY:" + market + ":" + str(candle_time),
                event_time=datetime.now().astimezone().isoformat(),
                events_path=events_path, snapshot_path=snapshot_path,
                initial_balance=initial_balance,
                quote_notional=trade_size, fee_rate=buy_fee_rate,
                max_slippage_rate=max_slippage_rate, now_ms=int(time.time() * 1000),
                metadata={
                    "take_net_return": actual_edge["net_return"],
                    "stop_net_return": stop_net_return,
                },
            )
            if recorded["duplicate_event"]:
                entry_rejections.append({
                    "market": market,
                    "reasons": ["duplicate_signal_event"],
                    "error": "this market signal candle was already recorded",
                })
                continue
            state = recorded["state"]
            entry_fills.append({
                "market": market, "score": candidate["score"],
                "expected_net_return": candidate["expected_net_return"],
                "actual_expected_net_return": actual_edge["net_return"],
                "fill": recorded["fill"],
                "duplicate_event": recorded["duplicate_event"],
            })
        except Exception as exc:
            entry_rejections.append({
                "market": candidate["market"], "reasons": ["paper_fill_rejected"],
                "error": str(exc)[:180],
            })

    final_state = reconcile_ledger(events_path, snapshot_path, initial_balance)
    return {
        "mode": "PAPER_ONLY_ONE_SHOT_CYCLE",
        "open_position_count": final_state["open_position_count"],
        "cash_balance": final_state["cash_balance"],
        "realized_pnl": final_state["realized_pnl"],
        "ledger_event_count": final_state["event_count"],
        "exit_decisions": exit_decisions,
        "exit_fills": exit_fills,
        "entry_fills": entry_fills,
        "entry_rejections": entry_rejections,
        "scanner": {
            "market_count": scan["market_count"],
            "candidate_count": scan["candidate_count"],
            "eligible_count": scan["eligible_count"],
            "errors": scan["errors"],
        },
        "bulk_orderbook_error": bulk_book_error,
        "errors": errors,
        "orders_submitted": 0,
        "ledger_written": any(not row["duplicate_event"] for row in exit_fills + entry_fills),
    }


@contextmanager
def _exclusive_cycle_lock(events_path):
    journal = Path(events_path)
    journal.parent.mkdir(parents=True, exist_ok=True)
    lock_path = str(journal) + ".cycle.lock"
    with open(lock_path, "a+", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def run_paper_engine_cycle(events_path, snapshot_path, *args, **kwargs):
    """Serialize cycles sharing a journal so scans cannot race each other."""
    validate_ledger_paths(events_path, snapshot_path)
    with _exclusive_cycle_lock(events_path):
        return _run_paper_engine_cycle(events_path, snapshot_path, *args, **kwargs)
