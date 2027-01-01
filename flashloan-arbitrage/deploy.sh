#!/usr/bin/env bash
set -euo pipefail

: "${RPC_URL:?Set RPC_URL}"
: "${PRIVATE_KEY:?Set PRIVATE_KEY locally; never commit or share it}"
: "${AAVE_POOL:?Set AAVE_POOL}"
: "${ROUTER_A:?Set ROUTER_A}"
: "${ROUTER_B:?Set ROUTER_B}"
: "${OWNER_ADDRESS:?Set OWNER_ADDRESS}"

if [[ "$AAVE_POOL" == "$ROUTER_A" || "$AAVE_POOL" == "$ROUTER_B" || "$ROUTER_A" == "$ROUTER_B" ]]; then
  echo "Pool and router addresses must be distinct" >&2
  exit 1
fi

forge build
forge create src/FlashLoanArbitrage.sol:FlashLoanArbitrage \
  --rpc-url "$RPC_URL" \
  --private-key "$PRIVATE_KEY" \
  --constructor-args "$AAVE_POOL" "$ROUTER_A" "$ROUTER_B" "$OWNER_ADDRESS" \
  --broadcast
