import test from "node:test";
import assert from "node:assert/strict";
import { calculateGrossProfit, calculateNetProfit, applySlippage } from "../src/math.js";
test("gross profit deducts flash premium",()=>assert.equal(calculateGrossProfit({amountIn:1000n,amountOut:1100n,premium:5n}),95n));
test("loss route has zero profit",()=>assert.equal(calculateGrossProfit({amountIn:1000n,amountOut:990n,premium:5n}),0n));
test("net profit deducts gas",()=>assert.equal(calculateNetProfit({amountIn:1000n,amountOut:1100n,premium:5n,gasCost:20n}),75n));
test("slippage uses integer floor",()=>assert.equal(applySlippage(10000n,30),9970n));
test("invalid slippage is rejected",()=>assert.throws(()=>applySlippage(100n,10000)));
