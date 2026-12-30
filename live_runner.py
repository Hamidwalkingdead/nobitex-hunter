"""Guarded Nobitex spot trader.

Default is observe-only. Live orders require NOBITEX_LIVE_TRADING=YES and
NOBITEX_TOKEN. No withdrawals, leverage, margin or transfers are implemented.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from market_data import fetch_orderbook
from paper_cycle import run_cycle
from team_orchestrator import build_team_report

BASE = "https://apiv2.nobitex.ir"
INTERVAL = 300
DEFAULT_TRADE_SIZE = 10_000_000  # RLS
MAX_ORDER_GUARD = 0.005           # 0.5% price protection


class NobitexAPI:
    def __init__(self, token: str, timeout: int = 20):
        if not token or len(token) < 16:
            raise ValueError("NOBITEX_TOKEN is missing or invalid")
        self.token = token
        self.timeout = timeout

    def request(self, path, payload=None, params=None):
        url = BASE + path
        data = None
        headers = {
            "Authorization": "Token " + self.token,
            "User-Agent": "Nobitex-Hunter/3.0",
            "Content-Type": "application/json",
        }
        method = "GET" if payload is None else "POST"
        if params:
            url += "?" + urllib.parse.urlencode(params)
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as response:
                result = json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise RuntimeError("Nobitex API request failed; trading cycle must stop") from exc
        if not isinstance(result, dict) or result.get("status") not in ("ok", "success"):
            code = result.get("code", "API_ERROR") if isinstance(result, dict) else "BAD_RESPONSE"
            raise RuntimeError("Nobitex rejected request: " + str(code))
        return result

    def balance(self, currency):
        # Use wallet summary so blocked funds are never treated as spendable.
        result = self.request("/v2/wallets", params={"currencies": currency.lower()})
        wallets = result.get("wallets", {})
        wallet = wallets.get(currency.upper(), {})
        total = float(wallet.get("balance", 0) or 0)
        blocked = float(wallet.get("blocked", 0) or 0)
        available = total - blocked
        if available < 0:
            raise RuntimeError("wallet available balance is negative")
        return available

    def place_market_order(self, side, market, quantity, reference_price):
        if side not in ("buy", "sell") or quantity <= 0 or reference_price <= 0:
            raise ValueError("invalid order parameters")
        src = market.split("-")[0].lower()
        payload = {
            "type": side,
            "execution": "market",
            "srcCurrency": src,
            "dstCurrency": "rls",
            "amount": format(quantity, ".8f").rstrip("0").rstrip("."),
            "price": round(reference_price * (1 + MAX_ORDER_GUARD if side == "buy" else 1 - MAX_ORDER_GUARD), 0),
            "clientOrderId": "nh" + secrets.token_hex(10),
        }
        result = self.request("/market/orders/add", payload)
        order = result.get("order")
        if not isinstance(order, dict) or not order.get("id"):
            raise RuntimeError("order accepted without a verifiable order id; stop for reconciliation")
        status = self.request("/market/orders/status", {"id": int(order["id"])})["order"]
        # Cancel any unfilled remainder so a stale market order cannot execute later.
        if status.get("status") in ("Active", "New") and float(status.get("unmatchedAmount", 0) or 0) > 0:
            self.request("/market/orders/update-status", {
                "order": int(order["id"]), "status": "canceled"
            })
            status = self.request("/market/orders/status", {"id": int(order["id"])})["order"]
        if status.get("status") in ("Active", "New"):
            raise RuntimeError("order remainder could not be confirmed canceled; stop for reconciliation")
        matched = float(status.get("matchedAmount", 0) or 0)
        avg = float(status.get("averagePrice", 0) or 0)
        if matched > 0 and avg <= 0:
            executed_value = float(status.get("totalPrice", 0) or 0)
            if executed_value > 0:
                avg = executed_value / matched
        if matched < 0 or matched > quantity * 1.0000001:
            raise RuntimeError("exchange returned invalid matched quantity")
        return {
            "id": int(order["id"]),
            "status": status.get("status"),
            "matched_amount": matched,
            "average_price": avg,
            "unmatched_amount": float(status.get("unmatchedAmount", 0) or 0),
            "client_order_id": payload["clientOrderId"],
        }


def load_json(path, default):
    p = Path(path)
    if not p.exists():
        return default
    with p.open(encoding="utf-8") as handle:
        value = json.load(handle)
    if not isinstance(value, dict):
        raise ValueError("state file must contain a JSON object")
    return value


def atomic_json(path, value):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    temp = p.with_suffix(p.suffix + ".tmp")
    with temp.open("w", encoding="utf-8") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temp, p)


def append_trade(path, row):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    exists = p.exists()
    with p.open("a", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=[
            "time", "market", "action", "price", "amount", "net_profit", "reason", "order_id"
        ])
        if not exists:
            writer.writeheader()
        writer.writerow(row)
        handle.flush()
        os.fsync(handle.fileno())


def _market_quote(market):
    book = fetch_orderbook(market)
    return float(book["bids"][0][0]), float(book["asks"][0][0])


def execute_exit(api, state, trades_path, position):
    market = position["market"]
    bid, _ = _market_quote(market)
    coin = market.split("-")[0].lower()
    wallet_qty = api.balance(coin)
    intended_qty = float(position["amount"]) / float(position["entry"])
    quantity = min(intended_qty, wallet_qty)
    if quantity <= 0:
        raise RuntimeError("no available coin balance for managed position " + market)
    order = api.place_market_order("sell", market, quantity, bid)
    filled = order["matched_amount"]
    if filled <= 0 or order["average_price"] <= 0:
        return {"action": "EXIT_PENDING", "market": market, "order": order}
    filled = min(filled, intended_qty)
    entry = float(position["entry"])
    cost_basis = filled * entry
    gross = filled * (order["average_price"] - entry)
    # Conservative fee estimate; final exchange trade ledger is authoritative.
    fee_rate = float(os.getenv("NOBITEX_FEE_RATE", "0.0025"))
    net = gross - (filled * entry + filled * order["average_price"]) * fee_rate
    remaining_qty = max(0.0, intended_qty - filled)
    position["amount"] = remaining_qty * entry
    state["balance"] = float(state.get("balance", 0)) + cost_basis + net
    if remaining_qty <= max(1e-12, intended_qty * 1e-8):
        state["positions"].remove(position)
    else:
        position["amount"] = remaining_qty * entry
    row = {
        "time": datetime.now(timezone.utc).isoformat(),
        "market": market, "action": "SELL", "price": order["average_price"],
        "amount": filled, "net_profit": net, "reason": "automated_exit",
        "order_id": order["id"],
    }
    append_trade(trades_path, row)
    return {"action": "SELL", "market": market, "filled": filled, "net_profit": net, "order": order}


def execute_entry(api, state, trades_path, proposal, trade_size):
    market = proposal["market"]
    _, ask = _market_quote(market)
    if api.balance("rls") < trade_size * 1.01:
        return {"action": "SKIP", "market": market, "reason": "insufficient_RLS_balance"}
    quantity = trade_size / ask
    order = api.place_market_order("buy", market, quantity, ask)
    filled = order["matched_amount"]
    avg = order["average_price"]
    if filled <= 0 or avg <= 0:
        return {"action": "BUY_PENDING", "market": market, "order": order}
    actual_cost = filled * avg
    state["positions"].append({
        "market": market, "entry": avg, "amount": actual_cost,
        "opened": time.time(), "exchange_order_id": order["id"],
        "quantity": filled,
    })
    fee_rate = float(os.getenv("NOBITEX_FEE_RATE", "0.0025"))
    state["balance"] = max(0.0, float(state.get("balance", 0)) - actual_cost * (1 + fee_rate))
    append_trade(trades_path, {
        "time": datetime.now(timezone.utc).isoformat(),
        "market": market, "action": "BUY", "price": avg,
        "amount": filled, "net_profit": 0, "reason": "four_role_approved",
        "order_id": order["id"],
    })
    return {"action": "BUY", "market": market, "filled": filled, "average_price": avg, "order": order}


def run_once(state_path, trades_path, trade_size, top_n, live):
    state = load_json(state_path, {"balance": 100_000_000, "positions": [], "profit": 0})
    if not isinstance(state.get("positions"), list):
        raise ValueError("state.positions must be a list")
    Path(trades_path).parent.mkdir(parents=True, exist_ok=True)
    if not Path(trades_path).exists():
        with open(trades_path, "w", newline="", encoding="utf-8") as handle:
            csv.writer(handle).writerow(["time", "market", "action", "price", "amount", "net_profit", "reason", "order_id"])
    api = NobitexAPI(os.getenv("NOBITEX_TOKEN", "")) if live else None
    if live:
        # Risk calculations use actual free balance plus the bot's cost-basis positions.
        state["balance"] = api.balance("rls")
    portfolio_equity = float(state["balance"]) + sum(
        float(position.get("amount", 0)) for position in state["positions"]
    )
    if portfolio_equity <= 0:
        raise RuntimeError("no positive RLS portfolio equity; entries are disabled")
    atomic_json(state_path, state)
    cycle = run_cycle(
        state_path, trades_path, trade_size=trade_size, top_n=top_n,
        initial_balance=portfolio_equity,
    )
    report = {
        "mode": "LIVE" if live else "OBSERVE_ONLY",
        "time": datetime.now(timezone.utc).isoformat(),
        "cycle": cycle,
        "team": build_team_report(cycle),
        "actions": [],
    }
    if not live:
        return report
    if state.get("execution_lock"):
        report["entry_blocked"] = "previous_order_outcome_requires_reconciliation"
        report["execution_lock"] = state["execution_lock"]
        return report
    # Exits first. Persist a lock before submitting so a timeout cannot cause duplicate orders.
    exit_markets = set(cycle.get("pending_exit_markets", []))
    for position in list(state["positions"]):
        if position.get("market") in exit_markets:
            state["execution_lock"] = {"market": position["market"], "side": "sell", "since": time.time()}
            atomic_json(state_path, state)
            report["actions"].append(execute_exit(api, state, trades_path, position))
            state.pop("execution_lock", None)
            atomic_json(state_path, state)
    if cycle.get("fatal_gate_error") or cycle.get("monitor_quote_errors"):
        report["entry_blocked"] = "risk_monitor_or_quote_error"
        return report
    for proposal in cycle.get("proposals", []):
        if not proposal.get("allowed"):
            continue
        if len(state["positions"]) >= int(os.getenv("NOBITEX_MAX_OPEN", "5")):
            break
        if any(p.get("market") == proposal["market"] for p in state["positions"]):
            continue
        state["execution_lock"] = {"market": proposal["market"], "side": "buy", "since": time.time()}
        atomic_json(state_path, state)
        action = execute_entry(api, state, trades_path, proposal, trade_size)
        report["actions"].append(action)
        state.pop("execution_lock", None)
        atomic_json(state_path, state)
        if action["action"] in ("BUY_PENDING",):
            report["entry_blocked"] = "order_fill_not_confirmed"
            break
    return report


def main():
    parser = argparse.ArgumentParser(description="Nobitex Hunter automatic spot trader")
    parser.add_argument("--state", default=os.path.expanduser("~/nobitex_hunter/live_state.json"))
    parser.add_argument("--trades", default=os.path.expanduser("~/nobitex_hunter/live_trades.csv"))
    parser.add_argument("--trade-size", type=float, default=float(os.getenv("NOBITEX_TRADE_SIZE_RLS", DEFAULT_TRADE_SIZE)))
    parser.add_argument("--top", type=int, default=15)
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    live = os.getenv("NOBITEX_LIVE_TRADING", "").strip().upper() == "YES"
    if live and not os.getenv("NOBITEX_TOKEN"):
        raise SystemExit("LIVE MODE REFUSED: NOBITEX_TOKEN is missing")
    if args.trade_size < 3_000_000:
        raise SystemExit("Trade size below Nobitex documented 3,000,000 RLS minimum")
    print("Nobitex Hunter | mode:", "LIVE SPOT" if live else "OBSERVE ONLY")
    while True:
        try:
            result = run_once(args.state, args.trades, args.trade_size, args.top, live)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            if args.once:
                break
            time.sleep(INTERVAL)
        except KeyboardInterrupt:
            print("Stopped cleanly.")
            break
        except Exception as exc:
            # Fail closed: no new order is attempted after an unexpected failure.
            print(json.dumps({"fatal_error": str(exc)[:240], "new_entries_blocked": True}, ensure_ascii=False))
            if args.once:
                raise
            time.sleep(60)


if __name__ == "__main__":
    main()
