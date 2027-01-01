"""Eight-role AI trading desk for Nobitex Hunter.

All roles are deterministic and inspectable. The desk only produces paper
trade plans; it never authenticates to Nobitex, writes the ledger, or submits
orders. News/social inputs are marked unavailable unless supplied explicitly.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
from datetime import datetime
from typing import Any

from risk_controls import evaluate_entry_risk


DESK_VERSION = "paper-desk-1.0"
MODE = "READ_ONLY_PAPER_DESK"


def _finite(value: Any, label: str) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(label + " must be numeric") from exc
    if not math.isfinite(result):
        raise ValueError(label + " must be finite")
    return result


def scan_agent(candidate: dict) -> dict:
    eligible = bool(candidate.get("eligible"))
    score = _finite(candidate.get("score", 0), "scan score")
    return {
        "agent": "SCAN",
        "status": "pass" if eligible else "reject",
        "score": score,
        "reason": "scanner_eligible" if eligible else "scanner_rejected",
    }


def vet_agent(candidate: dict) -> dict:
    """Independent sanity check of the scanner's published technical fields."""
    try:
        rsi = _finite(candidate.get("rsi"), "RSI")
        spread = _finite(candidate.get("spread"), "spread")
        edge = _finite(candidate.get("expected_net_return"), "expected net return")
        momentum = _finite(candidate.get("momentum_3"), "3-candle momentum")
        score = _finite(candidate.get("score"), "scanner score")
        checks = {
            "score_at_least_65": score >= 65,
            "rsi_in_range": 50 <= rsi <= 68,
            "spread_not_negative": spread >= 0,
            "net_edge_positive": edge > 0,
            "short_momentum_positive": momentum > 0,
        }
        passed = sum(checks.values())
        return {
            "agent": "VET",
            "status": "pass" if all(checks.values()) else "review",
            "checks": checks,
            "passed_checks": passed,
            "reason": "technical_cross_check",
        }
    except (TypeError, ValueError) as exc:
        return {
            "agent": "VET", "status": "reject",
            "checks": {}, "passed_checks": 0,
            "reason": "invalid_candidate_data: " + str(exc),
        }


def crawler_agent(news_context=None) -> dict:
    if not isinstance(news_context, dict) or not news_context:
        return {"agent": "CRAWLER", "status": "unavailable",
                "sentiment": None, "reason": "no_verified_news_feed_connected"}
    sentiment = str(news_context.get("sentiment", "unknown")).lower()
    if sentiment not in {"positive", "neutral", "negative"}:
        return {"agent": "CRAWLER", "status": "unavailable",
                "sentiment": None, "reason": "unsupported_news_sentiment"}
    return {"agent": "CRAWLER", "status": "observed",
            "sentiment": sentiment,
            "source": str(news_context.get("source", "user_supplied"))[:120]}


def social_agent(social_context=None) -> dict:
    if not isinstance(social_context, dict) or not social_context:
        return {"agent": "SOCIAL", "status": "unavailable",
                "sentiment": None, "reason": "no_verified_social_feed_connected"}
    sentiment = str(social_context.get("sentiment", "unknown")).lower()
    if sentiment not in {"positive", "neutral", "negative"}:
        return {"agent": "SOCIAL", "status": "unavailable",
                "sentiment": None, "reason": "unsupported_social_sentiment"}
    return {"agent": "SOCIAL", "status": "observed",
            "sentiment": sentiment,
            "source": str(social_context.get("source", "user_supplied"))[:120]}


def size_agent(candidate: dict, trade_size: float,
               stop_fraction: float = 0.02,
               target_fraction: float = 0.012,
               max_loss_fraction: float = 0.02) -> dict:
    trade_size = _finite(trade_size, "trade size")
    ask = _finite(candidate.get("ask"), "ask")
    stop_fraction = _finite(stop_fraction, "stop fraction")
    target_fraction = _finite(target_fraction, "target fraction")
    max_loss_fraction = _finite(max_loss_fraction, "max loss fraction")
    if trade_size <= 0 or ask <= 0:
        raise ValueError("trade size and ask must be positive")
    if not 0 < stop_fraction < 1 or not 0 < target_fraction < 1:
        raise ValueError("stop and target fractions must be between 0 and 1")
    if not 0 < max_loss_fraction < 1:
        raise ValueError("max loss fraction must be between 0 and 1")
    quantity = trade_size / ask
    stop_price = ask * (1.0 - stop_fraction)
    target_price = ask * (1.0 + target_fraction)
    modeled_stop_loss = trade_size * stop_fraction
    max_allowed_loss = trade_size * max_loss_fraction
    if modeled_stop_loss > max_allowed_loss + max(1e-9, trade_size * 1e-12):
        raise ValueError("modeled stop loss exceeds the configured risk budget")
    return {
        "agent": "SIZE",
        "status": "pass",
        "notional": trade_size,
        "quantity": quantity,
        "reference_entry": ask,
        "reference_stop": stop_price,
        "reference_target": target_price,
        "modeled_price_loss": modeled_stop_loss,
        "max_allowed_loss": max_allowed_loss,
        "risk_budget_fraction": max_loss_fraction,
        "note": "reference levels only; fees/slippage and actual fills may differ",
    }


def risk_agent(state: dict, trades: list, market: str,
               trade_size: float, **risk_limits) -> dict:
    result = evaluate_entry_risk(
        state, trades, market, trade_size, **risk_limits
    )
    return {"agent": "RISK", "status": "pass" if result["allowed"] else "block",
            **result}


def fills_agent(market: str, sizing: dict, risk: dict) -> dict:
    if sizing.get("status") != "pass":
        return {"agent": "FILLS", "status": "blocked",
                "order_type": None, "paper_order": None,
                "reason": "sizing_failed"}
    if risk.get("allowed") is not True:
        return {"agent": "FILLS", "status": "blocked",
                "order_type": None, "paper_order": None,
                "reason": "risk_gate_closed"}
    return {
        "agent": "FILLS",
        "status": "paper_plan_ready",
        "order_type": "paper_market_buy",
        "paper_order": {
            "market": market,
            "notional": sizing["notional"],
            "reference_price": sizing["reference_entry"],
            "quantity": sizing["quantity"],
            "stop_reference": sizing["reference_stop"],
            "target_reference": sizing["reference_target"],
        },
        "submitted_to_exchange": False,
    }


def chief_agent(agents: list[dict], candidate: dict) -> dict:
    by_name = {item["agent"]: item for item in agents}
    scan = by_name["SCAN"]
    vet = by_name["VET"]
    risk = by_name["RISK"]
    fills = by_name["FILLS"]
    hard_blocks = []
    if scan["status"] != "pass":
        hard_blocks.append("scanner_rejected")
    if vet["status"] != "pass":
        hard_blocks.append("independent_technical_review_failed")
    if risk["status"] != "pass":
        hard_blocks.extend(risk.get("reasons", []) or ["risk_gate_closed"])
    if fills["status"] != "paper_plan_ready":
        hard_blocks.append("paper_order_not_ready")
    decision = "PAPER_PLAN" if not hard_blocks else "NO_TRADE"
    return {
        "agent": "CHIEF",
        "decision": decision,
        "market": candidate.get("market"),
        "hard_blocks": list(dict.fromkeys(hard_blocks)),
        "summary": ("paper plan approved; no exchange order was sent"
                    if decision == "PAPER_PLAN"
                    else "trade rejected by one or more mandatory gates"),
    }


def evaluate_candidate(candidate: dict, state: dict, trades: list,
                       trade_size: float, news_context=None,
                       social_context=None, **risk_limits) -> dict:
    if not isinstance(candidate, dict) or not isinstance(state, dict):
        raise ValueError("candidate and state must be objects")
    market = str(candidate.get("market", "")).strip()
    if not market:
        raise ValueError("candidate.market is required")

    agents = [
        scan_agent(candidate),
        vet_agent(candidate),
        crawler_agent(news_context),
        social_agent(social_context),
    ]
    try:
        sizing = size_agent(candidate, trade_size)
    except (TypeError, ValueError) as exc:
        sizing = {"agent": "SIZE", "status": "reject", "reason": str(exc)}
    agents.append(sizing)

    try:
        risk = risk_agent(state, trades, market, trade_size, **risk_limits)
    except Exception as exc:
        risk = {"agent": "RISK", "status": "block",
                "allowed": False, "reasons": ["risk_evaluation_failed"],
                "error": str(exc)[:180]}
    agents.append(risk)
    agents.append(fills_agent(market, sizing, risk))
    agents.append(chief_agent(agents, candidate))

    return {
        "version": DESK_VERSION,
        "mode": MODE,
        "market": market,
        "agents": agents,
        "decision": agents[-1]["decision"],
        "paper_order": agents[-2].get("paper_order"),
        "orders_submitted": 0,
        "state_or_ledger_written": False,
    }


def run_desk(scan_result: dict, state: dict, trades: list,
             trade_size: float, **kwargs) -> dict:
    ranked = scan_result.get("ranked", [])
    if not isinstance(ranked, list):
        raise ValueError("scan_result.ranked must be a list")
    reviews = [
        evaluate_candidate(candidate, state, trades, trade_size, **kwargs)
        for candidate in ranked
    ]
    return {
        "version": DESK_VERSION,
        "mode": MODE,
        "market_count": scan_result.get("market_count", 0),
        "candidate_count": len(reviews),
        "paper_plans": sum(item["decision"] == "PAPER_PLAN" for item in reviews),
        "reviews": reviews,
        "orders_submitted": 0,
        "state_or_ledger_written": False,
    }


def _load_state_and_trades(state_path: str, trades_path: str):
    with open(state_path, encoding="utf-8") as handle:
        state = json.load(handle)
    if not isinstance(state, dict) or not isinstance(state.get("positions"), list):
        raise ValueError("invalid paper state")
    with open(trades_path, newline="", encoding="utf-8") as handle:
        trades = list(csv.DictReader(handle))
    return state, trades


def main():
    from scanner import scan_once
    parser = argparse.ArgumentParser(description="Nobitex Hunter eight-role paper desk")
    parser.add_argument("--state", default=os.path.expanduser("~/nobitex_hunter/state.json"))
    parser.add_argument("--trades", default=os.path.expanduser("~/nobitex_hunter/trades.csv"))
    parser.add_argument("--trade-size", type=float, default=10_000_000)
    parser.add_argument("--top", type=int, default=15)
    args = parser.parse_args()
    state, trades = _load_state_and_trades(args.state, args.trades)
    scan = scan_once(trade_notional=args.trade_size, top_n=args.top)
    print(json.dumps(run_desk(scan, state, trades, args.trade_size),
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
