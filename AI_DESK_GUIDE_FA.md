# Nobitex Hunter — Eight-role AI Paper Desk

This branch adds an inspectable, deterministic eight-role decision desk on top
of the existing read-only Nobitex scanner and risk controls.

## Roles
- SCAN: consumes the existing market scanner's eligibility and score.
- VET: independently checks technical fields before a candidate can pass.
- CRAWLER: reports news sentiment only when a supplied, labeled source exists.
- SOCIAL: reports social sentiment only when a supplied, labeled source exists.
- SIZE: calculates a reference quantity, stop, target and risk budget.
- RISK: applies the existing portfolio, exposure, daily-loss and cooldown gates.
- FILLS: prepares a paper-order plan only; it never submits an exchange order.
- CHIEF: combines mandatory gates and records the final decision.

News and social are explicitly unavailable by default. No sentiment is invented.
The desk is not an LLM swarm and does not claim eight independent AI models;
these are deterministic, testable software roles.

## Run on Termux
```sh
cd ~/nobitex-hunter
python ai_desk.py --trade-size 10000000 --top 15
```

The command reads the existing paper state and trade ledger and public market
data. It prints JSON decisions. It does not modify state/trades and cannot
place real orders. No API key, withdrawal permission or private credential is
required.

## Safety boundary
This branch is paper-only. The execution role emits `paper_order` proposals;
`orders_submitted` is always zero. No live-order adapter is included. A future
live adapter would require a separate reviewed change, explicit user approval,
exchange-specific permission checks and independent tests. Never store exchange
API keys or withdrawal credentials in GitHub.
