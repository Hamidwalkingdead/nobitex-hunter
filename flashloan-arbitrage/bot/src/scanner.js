import "dotenv/config";
import { Contract, JsonRpcProvider, Wallet, getAddress } from "ethers";
import { calculateGrossProfit, calculateAavePremium, applySlippage } from "./math.js";

const ROUTER_ABI = ["function getAmountsOut(uint amountIn,address[] path) view returns (uint[] amounts)"];
const POOL_ABI = ["function FLASHLOAN_PREMIUM_TOTAL() view returns (uint128)"];
const ERC20_ABI = ["function balanceOf(address) view returns (uint256)"];
const EXECUTOR_ABI = [
  "function owner() view returns (address)",
  "function routerA() view returns (address)",
  "function routerB() view returns (address)",
  "function startArbitrage(address asset,address intermediate,uint256 amount,uint256 minProfit,uint256 minIntermediateOut,uint256 minAssetOut,uint256 deadline,bool reverse)"
];

function required(name) {
  const value = process.env[name];
  if (!value) throw new Error("Missing environment variable: " + name);
  return value;
}
function routesFromEnv() {
  const data = JSON.parse(required("ROUTES_JSON"));
  if (!Array.isArray(data) || data.length === 0) throw new Error("ROUTES_JSON must be a non-empty array");
  return data.map((r, i) => {
    for (const k of ["asset", "intermediate", "routerA", "routerB"]) {
      if (r[k] === undefined) throw new Error("Route " + i + " missing " + k);
    }
    if (r.amount === undefined && !Array.isArray(r.amounts)) throw new Error("Route " + i + " needs amount or amounts");
    const amounts = (r.amounts ?? [r.amount]).map(BigInt);
    if (amounts.length === 0 || amounts.some(amount => amount <= 0n)) throw new Error("Route " + i + " has invalid amounts");
    return {
      asset: getAddress(r.asset), intermediate: getAddress(r.intermediate),
      routerA: getAddress(r.routerA), routerB: getAddress(r.routerB), reverse: Boolean(r.reverse ?? false), amounts
    };
  });
}
async function quoteRoute(provider, pool, route, weth, minNetProfit) {
  if (route.asset === route.intermediate || route.amount <= 0n) throw new Error("Invalid route");
  const routerA = new Contract(route.routerA, ROUTER_ABI, provider);
  const routerB = new Contract(route.routerB, ROUTER_ABI, provider);
  const leg1 = await routerA.getAmountsOut(route.amount, [route.asset, route.intermediate]);
  const midOut = leg1[leg1.length - 1];
  const leg2 = await routerB.getAmountsOut(midOut, [route.intermediate, route.asset]);
  const finalOut = leg2[leg2.length - 1];
  const available = await new Contract(route.asset, ERC20_ABI, provider).balanceOf(await pool.getAddress());
  if (available < route.amount) return { asset: route.asset, intermediate: route.intermediate, amount: route.amount.toString(), availableLiquidity: available.toString(), status: "insufficient-aave-liquidity" };
  const premiumBps = BigInt(await pool.FLASHLOAN_PREMIUM_TOTAL());
  const premium = calculateAavePremium(route.amount, premiumBps);
  const gross = calculateGrossProfit({ amountIn: route.amount, amountOut: finalOut, premium });
  const result = {
    asset: route.asset, intermediate: route.intermediate, amount: route.amount.toString(),
    intermediateOut: midOut.toString(), assetOut: finalOut.toString(),
    premiumBps: premiumBps.toString(), premium: premium.toString(), grossProfit: gross.toString()
  };
  if (route.asset !== weth) return { ...result, status: "manual-gas-valuation-required" };
  if (gross <= minNetProfit) return { ...result, status: "below-minimum-before-gas" };
  return { ...result, status: "quoted" };
}
async function maybeExecute(provider, executor, route, quote, slippageBps, minNetProfit, deadlineSeconds) {
  if (process.env.LIVE_EXECUTION !== "true") return { ...quote, execution: "scan-only" };
  const signer = new Wallet(required("PRIVATE_KEY"), provider);
  const signerAddress = await signer.getAddress();
  if (signerAddress.toLowerCase() !== (await executor.owner()).toLowerCase()) {
    throw new Error("Wallet is not the executor owner");
  }
  const [configuredRouterA, configuredRouterB] = await Promise.all([executor.routerA(), executor.routerB()]);
  const expectedFirstRouter = route.reverse ? configuredRouterB : configuredRouterA;
  const expectedSecondRouter = route.reverse ? configuredRouterA : configuredRouterB;
  if (route.routerA.toLowerCase() !== expectedFirstRouter.toLowerCase() || route.routerB.toLowerCase() !== expectedSecondRouter.toLowerCase()) {
    return { ...quote, execution: "skipped-executor-router-mismatch" };
  }
  const fee = await provider.getFeeData();
  const effectiveGasPrice = fee.gasPrice ?? fee.maxFeePerGas;
  if (effectiveGasPrice === null) throw new Error("Gas price unavailable; refusing execution");
  const minMid = applySlippage(BigInt(quote.intermediateOut), slippageBps);
  const minOut = applySlippage(BigInt(quote.assetOut), slippageBps);
  const deadline = Math.floor(Date.now() / 1000) + deadlineSeconds;
  const call = await executor.startArbitrage.populateTransaction(
    route.asset, route.intermediate, route.amount, 1n, minMid, minOut, deadline, route.reverse
  );
  const gasEstimate = await provider.estimateGas({ ...call, from: signerAddress });
  // Conservative buffer: Arbitrum L1 data fees and fee movement can exceed a simple
  // gasLimit × gasPrice estimate. This is a guardrail, not a guarantee.
  const gasCost = gasEstimate * effectiveGasPrice * 3n;
  const nativeBalance = await provider.getBalance(signerAddress);
  if (nativeBalance < gasCost) {
    return { ...quote, gasEstimate: gasEstimate.toString(), bufferedGasCost: gasCost.toString(), nativeBalance: nativeBalance.toString(), execution: "skipped-insufficient-native-gas" };
  }
  const minProfit = gasCost + minNetProfit;
  if (BigInt(quote.grossProfit) < minProfit) {
    return { ...quote, gasEstimate: gasEstimate.toString(), gasCost: gasCost.toString(), execution: "skipped-net-profit-too-low" };
  }
  const tx = await executor.connect(signer).startArbitrage(
    route.asset, route.intermediate, route.amount, minProfit, minMid, minOut, deadline, route.reverse,
    { gasLimit: gasEstimate * 150n / 100n }
  );
  const receipt = await tx.wait();
  return { ...quote, gasEstimate: gasEstimate.toString(), gasCost: gasCost.toString(), txHash: tx.hash, receiptStatus: receipt.status, execution: "transaction-mined" };
}
async function main() {
  const expectedChain = BigInt(required("CHAIN_ID"));
  const rpcUrls = (process.env.RPC_URLS ?? required("RPC_URL")).split(",").map(x => x.trim()).filter(Boolean);
  let provider;
  const rpcErrors = [];
  for (const url of rpcUrls) {
    const candidate = new JsonRpcProvider(url);
    try {
      const network = await candidate.getNetwork();
      if (network.chainId !== expectedChain) throw new Error("chain ID " + network.chainId + " does not match " + expectedChain);
      provider = candidate;
      console.log(JSON.stringify({ event: "rpc-connected", url, chainId: network.chainId.toString() }));
      break;
    } catch (e) {
      rpcErrors.push(url + ": " + String(e.message ?? e));
      candidate.destroy();
    }
  }
  if (!provider) throw new Error("All RPC endpoints failed: " + rpcErrors.join(" | "));
  const pool = new Contract(getAddress(required("AAVE_POOL")), POOL_ABI, provider);
  const weth = getAddress(required("WETH_ADDRESS"));
  const executorAddress = process.env.EXECUTOR_ADDRESS;
  const executor = executorAddress ? new Contract(getAddress(executorAddress), EXECUTOR_ABI, provider) : null;
  const routes = routesFromEnv();
  const slip = Number(process.env.SLIPPAGE_BPS ?? "30");
  if (!Number.isInteger(slip) || slip < 0 || slip >= 10000) throw new Error("Invalid SLIPPAGE_BPS");
  const minNet = BigInt(process.env.MIN_NET_PROFIT_WEI ?? "0");
  const interval = Number(process.env.SCAN_INTERVAL_MS ?? "15000");
  const deadlineSeconds = Number(process.env.TX_DEADLINE_SECONDS ?? "90");
  if (!Number.isInteger(interval) || interval < 1000) throw new Error("SCAN_INTERVAL_MS must be >= 1000");
  if (process.env.LIVE_EXECUTION === "true" && !executor) throw new Error("EXECUTOR_ADDRESS required for live execution");
  console.log(JSON.stringify({ event: "started", chainId: expectedChain.toString(), routeCount: routes.length, liveExecution: process.env.LIVE_EXECUTION === "true" }));
  for (;;) {
    scanCycle:
    for (const baseRoute of routes) {
      for (const amount of baseRoute.amounts) {
        const route = { ...baseRoute, amount };
        try {
          let q = await quoteRoute(provider, pool, route, weth, minNet);
          if (q.status === "quoted") q = await maybeExecute(provider, executor, route, q, slip, minNet, deadlineSeconds);
          console.log(JSON.stringify({ time: new Date().toISOString(), ...q }));
          if (q.execution === "transaction-mined") break scanCycle;
        } catch (e) {
          console.error(JSON.stringify({ time: new Date().toISOString(), asset: route.asset, intermediate: route.intermediate, amount: amount.toString(), error: String(e.message ?? e) }));
        }
      }
    }
    if (process.env.SCAN_ONCE === "true") return;
    await new Promise(resolve => setTimeout(resolve, interval));
  }
}
main().catch(e => { console.error(e); process.exitCode = 1; });
