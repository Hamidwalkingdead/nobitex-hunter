// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {IPool} from "@aave/core-v3/contracts/interfaces/IPool.sol";
import {IPoolAddressesProvider} from "@aave/core-v3/contracts/interfaces/IPoolAddressesProvider.sol";
import {IFlashLoanSimpleReceiver} from "@aave/core-v3/contracts/flashloan/interfaces/IFlashLoanSimpleReceiver.sol";
import {IERC20} from "@openzeppelin/contracts/token/ERC20/IERC20.sol";
import {SafeERC20} from "@openzeppelin/contracts/token/ERC20/utils/SafeERC20.sol";

interface IUniV2Router {
    function swapExactTokensForTokens(
        uint256 amountIn,
        uint256 amountOutMin,
        address[] calldata path,
        address to,
        uint256 deadline
    ) external returns (uint256[] memory amounts);
}

/// @notice Owner-operated, atomic two-router Aave V3 flash-loan arbitrage executor.
/// @dev Only execute after independently checking liquidity, fees, gas and route safety.
contract FlashLoanArbitrage is IFlashLoanSimpleReceiver {
    using SafeERC20 for IERC20;

    IPool public immutable override POOL;
    IUniV2Router public immutable routerA;
    IUniV2Router public immutable routerB;
    address public owner;
    bool private inFlashLoan;
    address private activeAsset;
    uint256 private startingBalance;
    uint256 private activeAmount;

    error NotOwner();
    error NotPool();
    error InvalidCallback();
    error InvalidRoute();
    error InsufficientProfit(uint256 actual, uint256 required);

    event ArbitrageExecuted(address indexed asset, address indexed intermediate, uint256 amount, uint256 premium, uint256 profit);
    event OwnershipTransferred(address indexed previousOwner, address indexed newOwner);

    modifier onlyOwner() {
        if (msg.sender != owner) revert NotOwner();
        _;
    }

    constructor(address pool, address firstRouter, address secondRouter, address initialOwner) {
        require(pool != address(0) && firstRouter != address(0) && secondRouter != address(0) && initialOwner != address(0), "zero address");
        require(firstRouter != secondRouter, "routers must differ");
        require(pool.code.length > 0 && firstRouter.code.length > 0 && secondRouter.code.length > 0, "address has no code");
        POOL = IPool(pool);
        routerA = IUniV2Router(firstRouter);
        routerB = IUniV2Router(secondRouter);
        owner = initialOwner;
        emit OwnershipTransferred(address(0), initialOwner);
    }

    function ADDRESSES_PROVIDER() external view override returns (IPoolAddressesProvider) {
        return POOL.ADDRESSES_PROVIDER();
    }

    function startArbitrage(
        address asset,
        address intermediate,
        uint256 amount,
        uint256 minProfit,
        uint256 minIntermediateOut,
        uint256 minAssetOut,
        uint256 deadline,
        bool reverse
    ) external onlyOwner {
        if (asset == address(0) || intermediate == address(0) || asset == intermediate || amount == 0 || deadline <= block.timestamp) revert InvalidRoute();
        if (inFlashLoan) revert InvalidCallback();
        inFlashLoan = true;
        activeAsset = asset;
        activeAmount = amount;
        startingBalance = IERC20(asset).balanceOf(address(this));
        bytes memory params = abi.encode(intermediate, minProfit, minIntermediateOut, minAssetOut, deadline, reverse);
        POOL.flashLoanSimple(address(this), asset, amount, params, 0);
        inFlashLoan = false;
        activeAsset = address(0);
        activeAmount = 0;
    }

    function executeOperation(
        address asset,
        uint256 amount,
        uint256 premium,
        address initiator,
        bytes calldata params
    ) external override returns (bool) {
        if (msg.sender != address(POOL)) revert NotPool();
        if (initiator != address(this) || !inFlashLoan || asset != activeAsset || amount != activeAmount) revert InvalidCallback();

        (address intermediate, uint256 minProfit, uint256 minIntermediateOut, uint256 minAssetOut, uint256 deadline, bool reverse) =
            abi.decode(params, (address, uint256, uint256, uint256, uint256, bool));
        if (intermediate == address(0) || intermediate == asset || deadline < block.timestamp) revert InvalidRoute();

        IUniV2Router firstRouter = reverse ? routerB : routerA;
        IUniV2Router secondRouter = reverse ? routerA : routerB;
        IERC20 tokenIn = IERC20(asset);
        IERC20 tokenMid = IERC20(intermediate);
        tokenIn.forceApprove(address(firstRouter), amount);
        address[] memory firstPath = new address[](2);
        firstPath[0] = asset;
        firstPath[1] = intermediate;
        uint256[] memory firstAmounts = firstRouter.swapExactTokensForTokens(amount, minIntermediateOut, firstPath, address(this), deadline);
        tokenIn.forceApprove(address(firstRouter), 0);

        uint256 midAmount = firstAmounts[firstAmounts.length - 1];
        tokenMid.forceApprove(address(secondRouter), midAmount);
        address[] memory secondPath = new address[](2);
        secondPath[0] = intermediate;
        secondPath[1] = asset;
        secondRouter.swapExactTokensForTokens(midAmount, minAssetOut, secondPath, address(this), deadline);
        tokenMid.forceApprove(address(secondRouter), 0);

        uint256 repayment = amount + premium;
        uint256 balance = tokenIn.balanceOf(address(this));
        uint256 requiredBalance = startingBalance + repayment;
        uint256 profit = balance > requiredBalance ? balance - requiredBalance : 0;
        if (profit < minProfit) revert InsufficientProfit(profit, minProfit);

        if (profit != 0) tokenIn.safeTransfer(owner, profit);
        tokenIn.forceApprove(address(POOL), repayment);
        emit ArbitrageExecuted(asset, intermediate, amount, premium, profit);
        return true;
    }

    function transferOwnership(address newOwner) external onlyOwner {
        require(newOwner != address(0), "zero owner");
        emit OwnershipTransferred(owner, newOwner);
        owner = newOwner;
    }

    function rescueToken(address token, uint256 amount) external onlyOwner {
        IERC20(token).safeTransfer(owner, amount);
    }
}
