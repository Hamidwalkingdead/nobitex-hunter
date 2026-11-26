# Nobitex Hunter — Termux Bridge

Private paper-trading project. No real orders and no API secrets.

## Files
- `nobitex_hunter_paper.py`: bot source
- `nobitex_hunter/state.json`: paper state
- `nobitex_hunter/trades.csv`: paper trade history

## Bridge
Run `bash hunter-bridge.sh push` to back up the three local files to this private repository.
Run `bash hunter-bridge.sh pull` to fetch the reviewed bot source from GitHub. The pull command backs up the local source first and does not overwrite local state or trade history.

Never put exchange API keys, passwords, recovery codes, or withdrawal credentials in this repository.
