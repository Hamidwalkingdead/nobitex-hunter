# Flash-loan route scanner

Quotes a configured two-router round trip against an Aave V3 Pool and reads the current flash-loan premium. The initial version only permits execution when the borrowed asset is WETH, so native gas wei can be compared to WETH base units without guessing an oracle price.

## Safety defaults
- LIVE_EXECUTION=false means scan-only.
- Live execution requires a deployed executor, matching chain ID, local private key, and wallet equal to executor owner.
- Never commit private keys or RPC credentials.
- Quotes can change before inclusion; failed transactions still cost gas.
- Experimental and unaudited: fork/testnet and disposable wallet first.

## Setup
```bash
npm install
cp .env.example .env
npm test
npm run scan
```
Configure a real EVM RPC, chain ID, official Aave V3 Pool, WETH address, verified V2-compatible routers, and actual token addresses/amounts. Keep LIVE_EXECUTION=false initially.

After deploying and testing the contract, set EXECUTOR_ADDRESS. Live execution is explicitly opt-in with LIVE_EXECUTION=true and PRIVATE_KEY supplied locally.

## Scope
Two-router asset → intermediate → asset route; Aave premium; slippage bounds; deadline; gas deducted before execution. No token discovery, automatic deployment, or guaranteed profit.
