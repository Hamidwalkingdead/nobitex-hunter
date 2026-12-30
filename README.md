# Nobitex Hunter — Four-role automatic spot trader

A dependency-free Python trading system for Nobitex spot markets (RLS pairs).
The four internal roles are market hunter, strategy analyst, risk manager,
and execution operator.

## Modes

- Default: observe-only; no authenticated request and no order submission.
- Live: requires both `NOBITEX_TOKEN` and `NOBITEX_LIVE_TRADING=YES`.
- Live mode uses the actual free RLS wallet balance for the entry risk gate.
- Spot only. No leverage, margin, withdrawals, transfers, or API-key storage in Git.
- Market orders carry a 0.5% price guard. Any unfilled remainder is canceled.
- A persistent execution lock prevents duplicate submissions after an uncertain
  network outcome. A locked state requires order reconciliation before restart.

## Termux

Update the local repository to the latest `audit/v2-engine` branch, then run:

```bash
bash run_live.sh
```

The script asks for the Nobitex API token once and stores it locally at
`~/.config/nobitex-hunter/token` with owner-only permissions. Create the API
token at Nobitex with trade permission only; do not enable withdrawal permission.
The script requires typing `START-LIVE` before it starts submitting real orders.

Defaults: 10,000,000 RLS per entry (1,000,000 toman), maximum 5 open positions,
5-minute scan interval. Adjust locally with `NOBITEX_TRADE_SIZE_RLS` and
`NOBITEX_MAX_OPEN`. Exchange minimum order value and available balance still apply.

## Files

- `team_orchestrator.py`: four-role decision/report layer.
- `paper_cycle.py`, `scanner.py`, `opportunity.py`: market research and candidate ranking.
- `risk_controls.py`, `position_monitor.py`: risk gates and position monitoring.
- `live_runner.py`: authenticated spot execution and position ledger.
- `live_state.json`, `live_trades.csv`: local live state and audit ledger; never commit these.

Never put exchange tokens, passwords, recovery codes, or account data in this repository.
The strategy is experimental; positive backtests or signals do not guarantee profit.
