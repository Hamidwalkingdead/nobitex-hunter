# Nobitex Hunter — Autonomous Paper-First Execution Plan

## User-selected target
- Exchange: Nobitex spot markets
- Desired operating style: autonomous scanning, entry selection, position monitoring, and exits
- Cost constraint: free/open-source tooling; no paid bot subscription
- Initial implementation: paper trading only; no live order endpoint is reachable from the autonomous loop

## Existing verified foundation
- `market_data.py`: public market stats, bulk/single order books, validated closed OHLCV, fresh quotes for open positions.
- `scanner.py` + `opportunity.py`: multi-market ranking with trend, momentum, volume, volatility, spread, depth, fees, and slippage.
- `position_manager.py`: stale-quote-aware exit decisions.
- `risk_controls.py`: position count, exposure, daily loss, consecutive-loss and cooldown gates.
- `backtest.py`: next-candle-open historical replay with conservative stop-first ordering.
- `paper_cycle.py`: read-only coordination; deliberately submits zero orders and writes no state.
- `engine_core.py`: pure calculations.

## Work required to reach autonomous paper trading
1. Implement a separate paper execution engine that consumes scanner candidates, evaluates every open position, and records simulated fills.
2. Use an append-only event journal and atomic state snapshots so restarts cannot silently duplicate entries or lose exits.
3. Add unique cycle/order IDs, duplicate-market protection, balance reconciliation, and explicit handling of partial/missing quotes.
4. Add portfolio-level kill switches: stale data, API errors, daily loss, drawdown, consecutive losses, and inconsistent state all stop new entries.
5. Add configurable market allowlist/denylist, trade size, max open positions, exposure, fee and slippage assumptions.
6. Add deterministic unit tests for entry/exit/restart/replay/idempotency and failure injection.
7. Run historical out-of-sample tests, then continuous paper trading with reports before any live-trading review.

## Live trading is intentionally out of scope for this branch
The current autonomous engine must not import or call private order endpoints. A later, separately reviewed adapter may be considered only after the paper acceptance criteria below are met and the user explicitly authorizes that stage. Any eventual API key must be restricted to read/trade permissions, with withdrawals disabled, stored only in local environment secrets, and never committed or pasted into chat.

## Acceptance gates
- No look-ahead in signals or backtests.
- Net results include both-side fees, spread and conservative slippage.
- No new entry if any open position lacks a fresh executable quote.
- State and event journal reconcile after forced process termination/restart.
- Repeated cycle execution is idempotent.
- CI tests pass; out-of-sample and continuous paper results are reported with drawdown and trade count, not win rate alone.
- No profitability claim based only on backtest or a short paper sample.

## Nobitex API notes to verify during implementation
- Public market data uses `https://apiv2.nobitex.ir`, including `/market/stats` and `/v3/orderbook`.
- Current API-key authentication is signed; do not assume that replacing a legacy token with an API key is sufficient.
- Spot order creation is a separate private API operation; order acceptance is not the same as a completed fill.
