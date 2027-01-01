# FlashLoan Arbitrage — Aave V3

An owner-operated Solidity executor for a **single atomic two-DEX route**:
borrow token A from Aave V3 → swap A to B on router A → swap B back to A on router B → repay principal + Aave premium → send surplus to owner.

## Important limitations

- This is an execution-contract starter, not a profitable trading bot and not audited.
- It does not discover opportunities or submit transactions automatically.
- A route can revert; gas is still spent when a submitted transaction reverts.
- Aave liquidity, supported assets, router compatibility, token behavior, pool fees, price impact and chain-specific addresses must be verified before use.
- Use a testnet/fork first. Never use a wallet holding personal funds for initial testing.
- Do not paste a seed phrase or private key into chat, GitHub, or source code.

## Build

Install Foundry, then from this directory:

```bash
forge install OpenZeppelin/openzeppelin-contracts@v4.9.6 --no-commit
forge install aave/aave-v3-core --no-commit
forge build
```

The dependency remappings are configured in `foundry.toml`.

## Execution flow

Call `startArbitrage` from the owner address. Supply the borrowed asset, intermediate asset, loan amount, minimum acceptable profit (in borrowed-token base units), minimum output for each swap, and a deadline. The contract accepts the Aave callback only from its configured pool and only when initiated by itself.

## Before any live deployment

1. Select one EVM chain and verify its official Aave V3 Pool and two trusted router addresses.
2. Verify both routers use the expected Uniswap-V2-compatible interface.
3. Simulate on a fork with real pool state.
4. Include Aave premium, both DEX fees, slippage, gas, and failed-transaction cost in profitability checks.
5. Obtain an independent security review. This code has not been audited.

No deployment or live trading is performed by this repository commit.
