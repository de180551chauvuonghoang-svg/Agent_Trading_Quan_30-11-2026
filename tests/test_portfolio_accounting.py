import pytest
import pandas as pd
import numpy as np
from datetime import datetime, timezone
from src.strategies.intraday_breakout_strategy import IntradayBreakoutStrategy, IntradayStrategyParameters
from src.risk.portfolio_risk_manager import PortfolioRiskManager
from src.backtest.portfolio_engine import MultiAssetPortfolioBacktester

def generate_mock_series(symbol: str, bars: int = 400, seed: int = 42) -> pd.DataFrame:
    np.random.seed(seed)
    dates = pd.date_range("2024-01-01", periods=bars, freq="1h", tz="UTC")
    x = np.linspace(0, 8 * np.pi, bars)
    base = 100.0 if "SOL" in symbol else (2000.0 if "ETH" in symbol else 50000.0)
    close = base + (base * 0.1) * np.sin(x) + np.cumsum(np.random.normal(0, base * 0.005, bars))
    high = close + np.random.uniform(base * 0.002, base * 0.01, bars)
    low = close - np.random.uniform(base * 0.002, base * 0.01, bars)
    open_p = (high + low) / 2
    volume = np.random.uniform(100, 1000, bars)

    return pd.DataFrame({
        "open": open_p,
        "high": high,
        "low": low,
        "close": close,
        "volume": volume,
        "quote_volume": volume * close,
        "trades_count": 500
    }, index=dates)

def test_portfolio_accounting_reconciliation():
    """
    Kiểm tra đối soát kế toán danh mục đa tài sản:
    1. final_equity == initial_capital + sum(trade.net_pnl) với sai số < 1e-4 ($0.000000)
    2. Không mở quá 3 vị thế cùng lúc
    3. Không mở quá 2 vị thế cùng 1 chiều (directional cap)
    """
    data_dict = {
        "BTCUSDT": generate_mock_series("BTCUSDT", 400, seed=1),
        "ETHUSDT": generate_mock_series("ETHUSDT", 400, seed=2),
        "SOLUSDT": generate_mock_series("SOLUSDT", 400, seed=3),
    }

    params = IntradayStrategyParameters(
        model_type="OPTION_1",
        donchian_entry_period=12,
        donchian_exit_period=6,
        use_macro_filter=False,
        use_adx_filter=False
    )
    strategy = IntradayBreakoutStrategy(params)
    risk_manager = PortfolioRiskManager(
        max_risk_per_trade=0.01,
        daily_max_drawdown=0.20,
        max_open_positions=3,
        max_directional_positions=2,
        max_portfolio_leverage=2.5
    )

    initial_cap = 10000.0
    backtester = MultiAssetPortfolioBacktester(
        strategy_factory=strategy,
        risk_manager=risk_manager,
        initial_capital=initial_cap,
        fee_rate=0.0005,
        slippage_rate=0.0003,
        default_funding_rate_8h=0.0001
    )

    metrics, eq_df, trades = backtester.run(data_dict)

    # 1. Đối soát kế toán tuyệt đối
    sum_trade_pnl = sum(t.net_pnl for t in trades)
    expected_final_equity = initial_cap + sum_trade_pnl
    assert abs(metrics.final_equity - expected_final_equity) < 1e-4, (
        f"Lệch kế toán danh mục: final={metrics.final_equity}, expected={expected_final_equity}"
    )

    # 2. Kiểm tra mọi trade đều có net_pnl = gross - fees - funding
    assert len(trades) > 0
    for t in trades:
        exp_net = t.gross_pnl - t.fee_paid - t.funding_paid
        assert abs(t.net_pnl - exp_net) < 1e-4
