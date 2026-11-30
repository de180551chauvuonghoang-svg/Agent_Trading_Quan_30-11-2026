import pytest
import pandas as pd
import numpy as np
from src.strategies.trend_atr_strategy import TrendAtrStrategy, StrategyParameters
from src.risk.risk_manager import RiskManager
from src.backtest.engine import EventDrivenBacktester

def generate_mock_price_series(bars: int = 500) -> pd.DataFrame:
    """Tạo chuỗi nến giả lập hình sin kèm xu hướng để kiểm tra khớp lệnh."""
    dates = pd.date_range("2024-01-01", periods=bars, freq="4h", tz="UTC")
    x = np.linspace(0, 10 * np.pi, bars)
    # Xu hướng tăng dần kèm biến động sóng
    close = 50000 + 10000 * np.sin(x) + 200 * np.arange(bars)
    high = close + np.random.uniform(100, 300, bars)
    low = close - np.random.uniform(100, 300, bars)
    open_p = (high + low) / 2
    volume = np.random.uniform(100, 500, bars)

    df = pd.DataFrame({
        "open": open_p,
        "high": high,
        "low": low,
        "close": close,
        "volume": volume,
        "quote_volume": volume * close,
        "trades_count": 1000
    }, index=dates)
    return df

def test_accounting_reconciliation():
    """
    Kiểm tra đối soát kế toán dứt điểm:
    1. final_equity == initial_capital + sum(trade.net_pnl)
    2. net_profit == total_trades * avg_trade_pnl
    3. Mọi chi phí phí sàn (fees) và funding rate đều được hạch toán nhất quán.
    """
    df = generate_mock_price_series(300)
    strategy = TrendAtrStrategy(StrategyParameters(resample_timeframe="4h", ema_fast=10, ema_slow=25))
    risk_manager = RiskManager(max_risk_per_trade=0.01, daily_max_drawdown=0.20, max_leverage=1.5)
    
    initial_cap = 10000.0
    backtester = EventDrivenBacktester(
        strategy=strategy,
        risk_manager=risk_manager,
        initial_capital=initial_cap,
        fee_rate=0.0005,
        slippage_rate=0.0003,
        default_funding_rate_8h=0.0001
    )

    metrics, equity_df, trades = backtester.run(df, symbol="BTCUSDT")

    # 1. Tổng PnL của tất cả các lệnh đóng
    sum_trade_pnl = sum(t.net_pnl for t in trades)

    # 2. Đối soát tuyệt đối với vốn cuối cùng
    expected_final_equity = initial_cap + sum_trade_pnl
    assert abs(metrics.final_equity - expected_final_equity) < 1e-4, (
        f"Lệch kế toán: final_equity={metrics.final_equity}, expected={expected_final_equity}"
    )

    # 3. Đối soát Net Profit
    assert abs(metrics.net_profit - sum_trade_pnl) < 1e-4, (
        f"Lệch Net Profit: net_profit={metrics.net_profit}, sum_pnl={sum_trade_pnl}"
    )

    # 4. Đối soát avg_trade_pnl
    assert abs(metrics.net_profit - (metrics.total_trades * metrics.avg_trade_pnl)) < 1e-4, (
        f"Lệch Lãi TB/lệnh: net_profit={metrics.net_profit}, trades*avg={metrics.total_trades * metrics.avg_trade_pnl}"
    )

    # 5. Phải có ít nhất 1 lệnh và mọi lệnh đều có net_pnl = gross_pnl - fee_paid - funding_paid
    assert len(trades) > 0
    for t in trades:
        expected_net = t.gross_pnl - t.fee_paid - t.funding_paid
        assert abs(t.net_pnl - expected_net) < 1e-4

def test_regime_strategy_accounting():
    from src.strategies.regime_trend_strategy import RegimeTrendStrategy, RegimeStrategyParameters
    df = generate_mock_price_series(300)
    strategy = RegimeTrendStrategy(RegimeStrategyParameters(
        model_type="OPTION_B",
        resample_timeframe="4h",
        donchian_entry_period=10,
        donchian_exit_period=5,
        use_macro_filter=False
    ))
    risk_manager = RiskManager(max_risk_per_trade=0.01, daily_max_drawdown=0.20, max_leverage=1.5)
    backtester = EventDrivenBacktester(
        strategy=strategy,
        risk_manager=risk_manager,
        initial_capital=10000.0
    )
    metrics, equity_df, trades = backtester.run(df, symbol="BTCUSDT")
    sum_trade_pnl = sum(t.net_pnl for t in trades)
    assert abs(metrics.final_equity - (10000.0 + sum_trade_pnl)) < 1e-4
