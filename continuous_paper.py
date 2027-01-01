"""Bounded continuous paper-trading session; public data only, no exchange orders."""
from __future__ import annotations

import argparse
import json
import math
import signal
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from paper_engine import run_paper_engine_cycle

STOP = False


def request_stop(_signum, _frame):
    global STOP
    STOP = True


def append_jsonl(path: Path, record: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n")
        handle.flush()


def main() -> int:
    parser = argparse.ArgumentParser(description="Continuous Nobitex paper trading only")
    parser.add_argument("--duration-seconds", type=int, default=20_700)
    parser.add_argument("--interval-seconds", type=int, default=300)
    parser.add_argument("--initial-balance-rls", type=float, default=500_000_000)
    parser.add_argument("--trade-size-rls", type=float, default=100_000_000)
    parser.add_argument("--top", type=int, default=15)
    parser.add_argument("--data-dir", default="runtime/paper-v2")
    args = parser.parse_args()
    if args.duration_seconds < 300 or args.duration_seconds > 20_700:
        parser.error("duration must be between 300 and 20700 seconds")
    if args.interval_seconds < 60 or args.interval_seconds > 3600:
        parser.error("interval must be between 60 and 3600 seconds")
    if not math.isfinite(args.initial_balance_rls) or args.initial_balance_rls <= 0:
        parser.error("initial paper balance must be positive")
    if not math.isfinite(args.trade_size_rls) or args.trade_size_rls <= 0:
        parser.error("paper trade size must be positive")
    if args.trade_size_rls * 1.01 > args.initial_balance_rls:
        parser.error("paper trade size plus fee buffer exceeds initial paper balance")
    if args.top < 1 or args.top > 50:
        parser.error("top must be between 1 and 50")

    data_dir = Path(args.data_dir)
    events_path = data_dir / "paper_events.jsonl"
    snapshot_path = data_dir / "paper_state.json"
    cycle_log = data_dir / "cycles.jsonl"
    summary_path = data_dir / "session_summary.json"
    data_dir.mkdir(parents=True, exist_ok=True)

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)
    started = time.monotonic()
    deadline = started + args.duration_seconds
    cycle = 0
    consecutive_errors = 0
    totals = {"entry_fills": 0, "exit_fills": 0, "orders_submitted": 0}
    print(json.dumps({
        "event": "paper_session_started",
        "started_at": datetime.now(timezone.utc).isoformat(),
        "duration_seconds": args.duration_seconds,
        "interval_seconds": args.interval_seconds,
        "initial_balance_rls": args.initial_balance_rls,
        "trade_size_rls": args.trade_size_rls,
        "top": args.top,
        "mode": "PAPER_ONLY_NO_PRIVATE_API_NO_REAL_ORDERS",
    }), flush=True)

    while not STOP and time.monotonic() < deadline:
        cycle += 1
        cycle_started = time.monotonic()
        stamp = datetime.now(timezone.utc).isoformat()
        try:
            result = run_paper_engine_cycle(
                events_path, snapshot_path,
                initial_balance=args.initial_balance_rls,
                trade_size=args.trade_size_rls,
                top_n=args.top,
                max_open_positions=5,
                max_total_exposure_ratio=0.50,
                max_daily_loss_ratio=0.02,
                max_consecutive_losses=3,
                cooldown_minutes=30,
            )
            record = {
                "cycle": cycle,
                "time": stamp,
                "status": "ok" if not result.get("fatal_error") else "degraded",
                "duration_seconds": round(time.monotonic() - cycle_started, 3),
                "result": result,
            }
            if result.get("fatal_error"):
                consecutive_errors += 1
            else:
                consecutive_errors = 0
                totals["entry_fills"] += len(result.get("entry_fills", []))
                totals["exit_fills"] += len(result.get("exit_fills", []))
                totals["orders_submitted"] += int(result.get("orders_submitted", 0))
            append_jsonl(cycle_log, record)
            print(json.dumps({
                "event": "paper_cycle",
                "cycle": cycle,
                "status": record["status"],
                "open_positions": result.get("open_position_count"),
                "ledger_events": result.get("ledger_event_count"),
                "entry_fills": len(result.get("entry_fills", [])),
                "exit_fills": len(result.get("exit_fills", [])),
                "orders_submitted": result.get("orders_submitted", 0),
                "errors": len(result.get("errors", [])) + len(result.get("scanner", {}).get("errors", [])),
            }, ensure_ascii=False), flush=True)
        except Exception as exc:
            consecutive_errors += 1
            append_jsonl(cycle_log, {
                "cycle": cycle, "time": stamp, "status": "error",
                "error": repr(exc)[:500],
            })
            print(json.dumps({
                "event": "paper_cycle_error", "cycle": cycle,
                "error": repr(exc)[:500],
                "consecutive_errors": consecutive_errors,
            }), flush=True)
            # Fail closed if persistent ledger/state errors prevent safe reconciliation.
            if consecutive_errors >= 5:
                break

        if consecutive_errors >= 5:
            break
        next_start = cycle_started + args.interval_seconds
        remaining = min(next_start, deadline) - time.monotonic()
        while remaining > 0 and not STOP:
            time.sleep(min(remaining, 5))
            remaining = min(next_start, deadline) - time.monotonic()

    elapsed = round(time.monotonic() - started, 3)
    summary = {
        "status": "stopped_by_signal" if STOP else (
            "stopped_after_repeated_errors" if consecutive_errors >= 5 else "duration_complete"
        ),
        "finished_at": datetime.now(timezone.utc).isoformat(),
        "elapsed_seconds": elapsed,
        "cycles": cycle,
        "consecutive_errors_at_stop": consecutive_errors,
        "totals": totals,
        "mode": "PAPER_ONLY_NO_PRIVATE_API_NO_REAL_ORDERS",
        "events_file": str(events_path),
        "snapshot_file": str(snapshot_path),
    }
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"event": "paper_session_finished", **summary}, ensure_ascii=False), flush=True)
    return 1 if consecutive_errors >= 5 else 0


if __name__ == "__main__":
    sys.exit(main())

# Session startup uses deterministic paper-only tests; public-data backtests run separately.
