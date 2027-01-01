# FlashLoan Arbitrage — Aave V3

An experimental Aave V3 flash-loan arbitrage system with:
- a Solidity executor for atomic token A → token B → token A routes in either direction across the configured two V2-compatible DEX routers;
- a Node.js scanner that quotes both legs, reads Aave's current flash-loan premium, checks pool token liquidity and calculates gross profit;
- an opt-in execution path that checks the owner wallet, estimates gas, applies a conservative gas buffer and checks native gas balance;
- Foundry contract tests and Node.js arithmetic/slippage tests.

**This is not a proven profitable strategy. It is unaudited. No contract has been deployed and no live transaction has been sent.** Scan-only mode is the default.

## Build and test

Install Foundry and Node.js 22+, then:

```bash
forge install OpenZeppelin/openzeppelin-contracts@v4.9.6 --no-commit
forge install aave/aave-v3-core --no-commit
forge build
forge test -vv
cd bot
npm install
npm test
```

## Arbitrum One scan

Copy `bot/arbitrum-one.env.example` to `bot/.env`. Keep `LIVE_EXECUTION=false`. Then:

```bash
cd bot
npm install
npm run scan
```

The scanner tests both router directions and a five-size WETH loan ladder, printing a JSON line for each route/size every 15 seconds. A scan-only GitHub Actions monitor also runs every five minutes. Possible statuses include insufficient Aave liquidity, manual gas valuation required, below minimum, or quoted. A quoted route is only a candidate based on current router quotes; it is not proof that a transaction will remain profitable after state changes.

## Local deployment (advanced; not performed automatically)

From this directory, run:

```bash
bash ./deploy.sh
```

The script defaults to the configured Arbitrum One Aave/Sushi/Camelot addresses, verifies chain ID 42161, derives the owner address from the key, and asks for the word `DEPLOY` before broadcasting. It prompts for the private key without echoing it. Use a dedicated wallet, not your everyday wallet.

Never paste a seed phrase or private key into ChatGPT, GitHub, a source file, or a shared screenshot. Deployment requires native ETH on Arbitrum for gas. Verify all addresses from official protocol documentation and simulate on a fork before deployment.

After deployment, set `EXECUTOR_ADDRESS` and the same wallet's `PRIVATE_KEY` in `bot/.env`. The contract can execute either router direction; the scanner checks that its route matches the deployed contract's router pair. Do not enable live mode until the contract has passed tests, its deployment has been verified on-chain, and both directions have been simulated on a fork. Live mode requires `LIVE_EXECUTION=true`; it is deliberately not enabled by the example config. When running locally in live mode, the bot continues scanning every 15 seconds and stops after at most one submitted trade per scan cycle.

## Safety and limitations

- Flash loans are atomic: if repayment or the minimum-profit check fails, the whole transaction reverts, but the sender still pays gas.
- Router quotes can become stale before mining. Slippage limits reduce but do not remove this risk.
- The scanner's gas buffer is conservative, not a guarantee; Arbitrum L1 data fees and fee changes can still differ.
- Gas valuation is only automatic for WETH-denominated loans because gas is paid in native ETH.
- This is an EVM DeFi project, not a Nobitex CEX bot.
- No profit is guaranteed. Never start with money you cannot afford to lose; obtain an independent security review before using real funds.
