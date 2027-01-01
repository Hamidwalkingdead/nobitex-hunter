#!/usr/bin/env bash
set -euo pipefail

RPC_URL="${RPC_URL:-https://arb1.arbitrum.io/rpc}"
AAVE_POOL="${AAVE_POOL:-0x794a61358D6845594F94dc1DB02A252b5b4814aD}"
ROUTER_A="${ROUTER_A:-0x1b02dA8Cb0d097eB8D57A175b88c7D8b47997506}"
ROUTER_B="${ROUTER_B:-0xc873fEcbd354f5A56E00E710B90EF4201db2448d}"

for command_name in forge cast; do
  if ! command -v "$command_name" >/dev/null 2>&1; then
    echo "Missing $command_name. Install Foundry before deploying." >&2
    exit 1
  fi
done

if [[ ! -d lib/openzeppelin-contracts ]]; then
  forge install OpenZeppelin/openzeppelin-contracts@v4.9.6 --no-commit
fi
if [[ ! -d lib/aave-v3-core ]]; then
  forge install aave/aave-v3-core --no-commit
fi

if [[ -z "${PRIVATE_KEY:-}" ]]; then
  read -r -s -p "Private key for a dedicated Arbitrum wallet (do not share it): " PRIVATE_KEY
  echo
fi
if [[ -z "$PRIVATE_KEY" ]]; then
  echo "A private key is required." >&2
  exit 1
fi

OWNER_ADDRESS="${OWNER_ADDRESS:-$(cast wallet address --private-key "$PRIVATE_KEY")}"

if [[ "$ROUTER_A" == "$ROUTER_B" || "$AAVE_POOL" == "$ROUTER_A" || "$AAVE_POOL" == "$ROUTER_B" ]]; then
  echo "Pool and router addresses must be distinct" >&2
  exit 1
fi

CHAIN_ID="$(cast chain-id --rpc-url "$RPC_URL")"
if [[ "$CHAIN_ID" != "42161" ]]; then
  echo "Wrong network: expected Arbitrum One (42161), got $CHAIN_ID" >&2
  exit 1
fi

echo "Network: Arbitrum One ($CHAIN_ID)"
echo "Executor owner: $OWNER_ADDRESS"
echo "Aave pool: $AAVE_POOL"
echo "Router A: $ROUTER_A"
echo "Router B: $ROUTER_B"
for contract_address in "$AAVE_POOL" "$ROUTER_A" "$ROUTER_B"; do
  contract_code="$(cast code "$contract_address" --rpc-url "$RPC_URL")"
  if [[ "$contract_code" == "0x" ]]; then
    echo "No contract code at $contract_address; refusing deployment." >&2
    exit 1
  fi
done
NATIVE_BALANCE="$(cast balance "$OWNER_ADDRESS" --rpc-url "$RPC_URL")"
if [[ "$NATIVE_BALANCE" == "0" ]]; then
  echo "The deployment wallet has no native ETH for gas." >&2
  exit 1
fi
echo "Wallet native balance (wei): $NATIVE_BALANCE"
read -r -p "Type DEPLOY to deploy the unaudited contract: " CONFIRM
if [[ "$CONFIRM" != "DEPLOY" ]]; then
  echo "Deployment cancelled."
  exit 0
fi

forge build
forge create src/FlashLoanArbitrage.sol:FlashLoanArbitrage \
  --rpc-url "$RPC_URL" \
  --private-key "$PRIVATE_KEY" \
  --constructor-args "$AAVE_POOL" "$ROUTER_A" "$ROUTER_B" "$OWNER_ADDRESS" \
  --broadcast
