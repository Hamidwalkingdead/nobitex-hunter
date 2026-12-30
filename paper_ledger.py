"""Crash-safe, append-only paper ledger.

This module is local-file only. It never contacts Nobitex or places orders.
The JSONL event journal is authoritative; the JSON snapshot is rebuildable. The seed balance is immutable.
Use separate paths under a new v2 directory; exact legacy state/trades paths are blocked.
"""
from __future__ import annotations

import copy
import datetime as dt
import fcntl
import json
import math
import os
import tempfile
from contextlib import contextmanager
from pathlib import Path


def _finite(value, label, *, positive=False, nonnegative=False):
    if isinstance(value, bool):
        raise ValueError(label + " must not be boolean")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(label + " must be numeric") from exc
    if not math.isfinite(number):
        raise ValueError(label + " must be finite")
    if positive and number <= 0:
        raise ValueError(label + " must be positive")
    if nonnegative and number < 0:
        raise ValueError(label + " must be non-negative")
    return number


def _validate_time(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("event time must be an ISO-8601 string")
    try:
        parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError("event time must include a timezone offset")
    except ValueError as exc:
        raise ValueError("invalid timezone-aware event time") from exc
    return value


def _validate_market(value):
    if not isinstance(value, str) or not value.endswith("-rls") or not value[:-4].isalnum():
        raise ValueError("market must be a valid RLS spot pair")
    return value.lower()


def validate_ledger_paths(events_path, snapshot_path):
    """Reject writes to the user's legacy paper files or a shared file path."""
    events = Path(events_path).expanduser().resolve()
    snapshot = Path(snapshot_path).expanduser().resolve()
    if events == snapshot:
        raise ValueError("event journal and state snapshot must be different files")
    home = Path.home().resolve()
    protected = {
        (home / "nobitex_hunter" / "state.json").resolve(),
        (home / "nobitex_hunter" / "trades.csv").resolve(),
        (home / "nobitex_hunter_paper.py").resolve(),
    }
    if events in protected or snapshot in protected:
        raise ValueError("legacy user paper files are protected; use separate v2 paths")
    if events.suffix.lower() != ".jsonl" or snapshot.suffix.lower() != ".json":
        raise ValueError("paper ledger requires separate .jsonl and .json files")
    return events, snapshot


def _new_state(initial_balance):
    initial_balance = _finite(initial_balance, "initial_balance", positive=True)
    return {
        "schema_version": 1,
        "initial_balance": initial_balance,
        "cash_balance": initial_balance,
        "realized_pnl": 0.0,
        "positions": {},
        "event_count": 0,
        "applied_event_ids": [],
    }


def _apply_event(state, event):
    if not isinstance(event, dict):
        raise ValueError("event must be an object")
    event_id = event.get("event_id")
    if not isinstance(event_id, str) or not event_id.strip() or event_id != event_id.strip():
        raise ValueError("event_id is required and must be trimmed")
    if event_id in state["applied_event_ids"]:
        raise ValueError("duplicate event_id")
    action = str(event.get("action", "")).upper()
    if action not in ("BUY", "SELL"):
        raise ValueError("action must be BUY or SELL")
    market = _validate_market(event.get("market"))
    timestamp = _validate_time(event.get("time"))
    price = _finite(event.get("price"), "price", positive=True)
    quantity = _finite(event.get("quantity"), "quantity", positive=True)
    fee = _finite(event.get("fee"), "fee", nonnegative=True)
    notional = price * quantity
    if not math.isfinite(notional):
        raise ValueError("trade notional overflow")
    if fee >= notional:
        raise ValueError("fee must be smaller than trade notional")

    next_state = copy.deepcopy(state)
    if action == "BUY":
        if market in next_state["positions"]:
            raise ValueError("market already has an open paper position")
        metadata = event.get("metadata", {})
        if not isinstance(metadata, dict):
            raise ValueError("event metadata must be an object")
        take_net_return = _finite(metadata.get("take_net_return", 0.012), "take_net_return", positive=True)
        stop_net_return = _finite(metadata.get("stop_net_return", -0.02), "stop_net_return")
        if take_net_return >= 1 or not -1 < stop_net_return < 0:
            raise ValueError("invalid position exit thresholds")
        total_cost = notional + fee
        if next_state["cash_balance"] + 1e-9 < total_cost:
            raise ValueError("insufficient paper cash balance")
        next_state["cash_balance"] -= total_cost
        next_state["positions"][market] = {
            "market": market,
            "quantity": quantity,
            "entry_notional": notional,
            "entry_fee": fee,
            "opened_at": timestamp,
            "take_net_return": take_net_return,
            "stop_net_return": stop_net_return,
        }
        event["realized_pnl"] = 0.0
    else:
        position = next_state["positions"].get(market)
        if position is None:
            raise ValueError("cannot sell a market without an open paper position")
        held_quantity = _finite(position["quantity"], "held quantity", positive=True)
        if quantity > held_quantity + max(1e-12, held_quantity * 1e-10):
            raise ValueError("sell quantity exceeds open paper position")
        allocated_ratio = min(1.0, quantity / held_quantity)
        allocated_entry = position["entry_notional"] * allocated_ratio
        allocated_buy_fee = position["entry_fee"] * allocated_ratio
        proceeds_after_fee = notional - fee
        pnl = proceeds_after_fee - allocated_entry - allocated_buy_fee
        next_state["cash_balance"] += proceeds_after_fee
        next_state["realized_pnl"] += pnl
        event["realized_pnl"] = pnl
        remaining = held_quantity - quantity
        if remaining <= max(1e-12, held_quantity * 1e-10):
            del next_state["positions"][market]
        else:
            position["quantity"] = remaining
            position["entry_notional"] -= allocated_entry
            position["entry_fee"] -= allocated_buy_fee

    if not math.isfinite(next_state["cash_balance"]) or not math.isfinite(next_state["realized_pnl"]):
        raise ValueError("paper ledger arithmetic overflow")
    next_state["event_count"] += 1
    next_state["applied_event_ids"].append(event_id)
    return next_state


def _read_events(events_path):
    path = Path(events_path)
    if not path.exists():
        return []
    events = []
    seen = set()
    with path.open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, 1):
            if not line.endswith("\n"):
                raise ValueError("unterminated journal record at line " + str(line_number))
            try:
                event = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError("invalid journal JSON at line " + str(line_number)) from exc
            if not isinstance(event, dict):
                raise ValueError("journal record must be an object")
            sequence = event.get("seq")
            if not isinstance(sequence, int) or isinstance(sequence, bool) or sequence != line_number:
                raise ValueError("journal sequence mismatch at line " + str(line_number))
            event_id = event.get("event_id")
            if not isinstance(event_id, str) or not event_id or event_id in seen:
                raise ValueError("missing or duplicate journal event_id")
            seen.add(event_id)
            events.append(event)
    return events


def rebuild_state(initial_balance, events):
    state = _new_state(initial_balance)
    if events:
        recorded_seed = _finite(events[0].get("ledger_initial_balance"), "journal initial balance", positive=True)
        if recorded_seed != state["initial_balance"]:
            raise ValueError("initial balance does not match journal seed")
        for event in events:
            if _finite(event.get("ledger_initial_balance"), "journal initial balance", positive=True) != recorded_seed:
                raise ValueError("journal seed balance changed")
    for expected_seq, event in enumerate(events, 1):
        if event.get("seq") != expected_seq:
            raise ValueError("journal sequence is not contiguous")
        state = _apply_event(state, event)
    return state


def _guard_empty_journal(snapshot_path, initial_balance):
    """Do not silently reset a snapshot when its authoritative journal vanished."""
    path = Path(snapshot_path)
    if not path.exists():
        return
    try:
        with path.open("r", encoding="utf-8") as handle:
            snapshot = json.load(handle)
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError("empty journal cannot recover an unreadable snapshot") from exc
    if not isinstance(snapshot, dict) or snapshot.get("event_count") != 0:
        raise ValueError("journal is empty but snapshot indicates prior events")
    saved_seed = _finite(snapshot.get("initial_balance"), "snapshot initial balance", positive=True)
    if saved_seed != _finite(initial_balance, "initial_balance", positive=True):
        raise ValueError("initial balance does not match empty-ledger snapshot")


def _fsync_directory(directory):
    descriptor = os.open(str(directory), os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _write_snapshot_atomic(snapshot_path, state):
    path = Path(snapshot_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(state, handle, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        _fsync_directory(path.parent)
    except Exception:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
        raise


@contextmanager
def _exclusive_lock(events_path):
    journal = Path(events_path)
    journal.parent.mkdir(parents=True, exist_ok=True)
    lock_path = str(journal) + ".lock"
    with open(lock_path, "a+", encoding="utf-8") as lock_handle:
        fcntl.flock(lock_handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock_handle.fileno(), fcntl.LOCK_UN)


def commit_event(event, events_path, snapshot_path, initial_balance):
    """Append one idempotent fill event, then atomically refresh its snapshot.

    A retry with the same event_id never applies the fill twice. If the process
    stops after journal fsync but before snapshot replace, the next call replays
    the journal and repairs the snapshot before continuing.
    """
    validate_ledger_paths(events_path, snapshot_path)
    if not isinstance(event, dict):
        raise ValueError("event must be an object")
    event_id = event.get("event_id")
    if not isinstance(event_id, str) or not event_id.strip():
        raise ValueError("event_id is required")
    with _exclusive_lock(events_path):
        events = _read_events(events_path)
        if not events:
            _guard_empty_journal(snapshot_path, initial_balance)
        state = rebuild_state(initial_balance, events)
        if event_id in state["applied_event_ids"]:
            _write_snapshot_atomic(snapshot_path, state)
            return {"duplicate": True, "state": state, "event": None}

        record = dict(event)
        record["ledger_initial_balance"] = _finite(initial_balance, "initial_balance", positive=True)
        record["seq"] = len(events) + 1
        next_state = _apply_event(state, record)
        journal = Path(events_path)
        journal.parent.mkdir(parents=True, exist_ok=True)
        encoded = json.dumps(record, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        with journal.open("a", encoding="utf-8") as handle:
            handle.write(encoded + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        _fsync_directory(journal.parent)
        _write_snapshot_atomic(snapshot_path, next_state)
        return {"duplicate": False, "state": next_state, "event": record}


def read_paper_events(events_path):
    """Read validated journal events for reporting and risk controls."""
    return _read_events(events_path)


def reconcile_ledger(events_path, snapshot_path, initial_balance):
    """Rebuild the snapshot from the authoritative append-only journal.

    Never trusts a potentially stale snapshot over the fsynced event history.
    """
    validate_ledger_paths(events_path, snapshot_path)
    with _exclusive_lock(events_path):
        events = _read_events(events_path)
        if not events:
            _guard_empty_journal(snapshot_path, initial_balance)
        state = rebuild_state(initial_balance, events)
        _write_snapshot_atomic(snapshot_path, state)
        return {
            "event_count": len(events),
            "cash_balance": state["cash_balance"],
            "realized_pnl": state["realized_pnl"],
            "open_position_count": len(state["positions"]),
            "snapshot_rebuilt": True,
        }
