// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {FlashLoanArbitrage} from "../src/FlashLoanArbitrage.sol";
import {IFlashLoanSimpleReceiver} from "@aave/core-v3/contracts/flashloan/interfaces/IFlashLoanSimpleReceiver.sol";

contract MockToken {
    mapping(address => uint256) public balanceOf;
    mapping(address => mapping(address => uint256)) public allowance;
    function mint(address to, uint256 amount) external { balanceOf[to] += amount; }
    function approve(address spender, uint256 amount) external returns (bool) { allowance[msg.sender][spender] = amount; return true; }
    function transfer(address to, uint256 amount) external returns (bool) {
        require(balanceOf[msg.sender] >= amount, "balance");
        balanceOf[msg.sender] -= amount; balanceOf[to] += amount; return true;
    }
    function transferFrom(address from, address to, uint256 amount) external returns (bool) {
        require(balanceOf[from] >= amount, "balance");
        uint256 allowed = allowance[from][msg.sender];
        require(allowed >= amount, "allowance");
        if (allowed != type(uint256).max) allowance[from][msg.sender] = allowed - amount;
        balanceOf[from] -= amount; balanceOf[to] += amount; return true;
    }
}

contract MockPool {
    uint128 public premium = 1;
    address public ADDRESSES_PROVIDER = address(0x1234);
    function flashLoanSimple(address receiver, address asset, uint256 amount, bytes calldata params, uint16) external {
        MockToken(asset).mint(receiver, amount);
        bool ok = IFlashLoanSimpleReceiver(receiver).executeOperation(asset, amount, premium, receiver, params);
        require(ok, "callback failed");
        require(MockToken(asset).transferFrom(receiver, address(this), amount + premium), "repayment failed");
    }
}

contract MockRouter {
    uint256 public numerator;
    uint256 public denominator;
    constructor(uint256 n, uint256 d) { numerator = n; denominator = d; }
    function getAmountsOut(uint256 amountIn, address[] calldata path) external view returns (uint256[] memory amounts) {
        amounts = new uint256[](path.length);
        amounts[0] = amountIn;
        for (uint256 i = 1; i < path.length; i++) amounts[i] = amounts[i - 1] * numerator / denominator;
    }
    function swapExactTokensForTokens(uint256 amountIn, uint256 amountOutMin, address[] calldata path, address to, uint256)
        external returns (uint256[] memory amounts)
    {
        require(path.length == 2, "path");
        require(MockToken(path[0]).transferFrom(msg.sender, address(this), amountIn), "input transfer");
        uint256 out = amountIn * numerator / denominator;
        require(out >= amountOutMin, "min out");
        MockToken(path[1]).mint(to, out);
        amounts = new uint256[](2); amounts[0] = amountIn; amounts[1] = out;
    }
}

contract FlashLoanArbitrageTest {
    MockToken private asset;
    MockToken private intermediate;
    MockPool private pool;
    MockRouter private routerA;
    MockRouter private routerB;
    FlashLoanArbitrage private executor;

    function setUp() public {
        asset = new MockToken();
        intermediate = new MockToken();
        pool = new MockPool();
        routerA = new MockRouter(1, 1);
        routerB = new MockRouter(110, 100);
        executor = new FlashLoanArbitrage(address(pool), address(routerA), address(routerB), address(this));
    }

    function testProfitableLoanRepaysAndPaysSurplus() public {
        executor.startArbitrage(address(asset), address(intermediate), 1000, 50, 1000, 1100, block.timestamp + 100, false);
        require(asset.balanceOf(address(this)) == 99, "wrong profit");
        require(asset.balanceOf(address(pool)) == 1001, "loan not repaid");
        require(asset.balanceOf(address(executor)) == 0, "dust left");
    }

    function testReverseRouterDirectionRepaysAndPaysSurplus() public {
        executor.startArbitrage(address(asset), address(intermediate), 1000, 50, 1100, 1100, block.timestamp + 100, true);
        require(asset.balanceOf(address(this)) == 99, "wrong reverse profit");
        require(asset.balanceOf(address(pool)) == 1001, "reverse loan not repaid");
        require(asset.balanceOf(address(executor)) == 0, "reverse dust left");
    }

    function testUnprofitableLoanRevertsAtomically() public {
        routerB = new MockRouter(1, 1);
        executor = new FlashLoanArbitrage(address(pool), address(routerA), address(routerB), address(this));
        (bool ok,) = address(executor).call(abi.encodeCall(
            executor.startArbitrage,
            (address(asset), address(intermediate), 1000, 1, 1000, 1000, block.timestamp + 100, false)
        ));
        require(!ok, "unprofitable route must revert");
        require(asset.balanceOf(address(this)) == 0, "profit must not be paid");
        require(asset.balanceOf(address(executor)) == 0, "loan must roll back");
    }

    function testRejectsCallbackFromNonPool() public {
        (bool ok,) = address(executor).call(abi.encodeCall(
            executor.executeOperation,
            (address(asset), 1000, 1, address(executor), bytes(""))
        ));
        require(!ok, "unauthorized callback accepted");
    }
}
