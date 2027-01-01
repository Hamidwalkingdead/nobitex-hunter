export function calculateGrossProfit({ amountIn, amountOut, premium }) {
  return amountOut > amountIn + premium ? amountOut - amountIn - premium : 0n;
}
export function calculateNetProfit({ amountIn, amountOut, premium, gasCost }) {
  const gross = calculateGrossProfit({ amountIn, amountOut, premium });
  return gross > gasCost ? gross - gasCost : 0n;
}
export function applySlippage(amountOut, slippageBps) {
  if (!Number.isInteger(slippageBps) || slippageBps < 0 || slippageBps >= 10000) throw new Error("SLIPPAGE_BPS must be 0..9999");
  return amountOut * BigInt(10000 - slippageBps) / 10000n;
}
export function calculateAavePremium(amount, premiumBps) {
  // Aave PercentageMath.percentMul rounds half up, rather than truncating.
  return (amount * premiumBps + 5000n) / 10000n;
}
