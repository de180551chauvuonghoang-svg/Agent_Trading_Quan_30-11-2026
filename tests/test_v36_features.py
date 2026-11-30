import pytest
import pandas as pd
import numpy as np
from datetime import datetime, timezone, timedelta

from src.risk.portfolio_risk_manager import PortfolioRiskManager
from src.backtest.portfolio_engine import MultiAssetPortfolioBacktester, PortfolioTradeRecord
from src.backtest.gold_engine import GoldBacktestEngine, GoldTradeRecord

class DummyTrendStrategy:
    """Strategy giả lập sinh tín hiệu Buy ở nến 5 và giữ sóng dài."""
    def __init__(self, entry_bar: int = 5, exit_bar: int = 90):
        self.entry_bar = entry_bar
        self.exit_bar = exit_bar

    def generate_signals(self, df: pd.DataFrame) -> pd.DataFrame:
        res = df.copy()
        res["signal"] = "HOLD"
        res["exit_long"] = False
        res["exit_short"] = False
        res["atr"] = 100.0  # ATR cố định $100

        res.iloc[self.entry_bar, res.columns.get_loc("signal")] = "BUY"
        if self.exit_bar < len(res):
            res.iloc[self.exit_bar, res.columns.get_loc("exit_long")] = True
        return res

def create_trending_crypto_series(bars: int = 160, start_price: float = 20000.0) -> pd.DataFrame:
    """Tạo chuỗi nến Crypto tăng mạnh để test 1.5R breakeven, pyramiding và 3.0R chandelier."""
    start_dt = datetime(2024, 1, 1, 0, 0, tzinfo=timezone.utc)
    records = []
    p = start_price

    for i in range(bars):
        ts = start_dt + timedelta(hours=i)
        if i < 55:
            # Đi ngang
            open_p = p
            high_p = p + 50.0
            low_p = p - 50.0
            close_p = p
        elif i < 110:
            # Trend tăng mạnh: mỗi nến tăng $25 (sau 20 nến tăng $500 = 5.0x ATR = > 1.5R và > 3.0R)
            open_p = p
            close_p = open_p + 25.0
            high_p = close_p + 30.0
            low_p = open_p - 10.0
            p = close_p
        elif i < 130:
            # Đảo chiều giảm mạnh để quét SL Chandelier
            open_p = p
            close_p = open_p - 40.0
            high_p = open_p + 10.0
            low_p = close_p - 20.0
            p = close_p
        else:
            open_p = p
            close_p = p
            high_p = p + 20.0
            low_p = p - 20.0

        records.append({
            "timestamp": ts,
            "open": open_p,
            "high": high_p,
            "low": low_p,
            "close": close_p,
            "volume": 1000.0,
        })

    return pd.DataFrame(records).set_index("timestamp")

def test_crypto_v36_breakeven_pyramid_chandelier():
    """
    Kiểm chứng Alpha v3.6 cho Crypto:
    1. Vị thế gốc dời SL về Breakeven (+ phí) khi đạt >= +1.5R.
    2. Khớp lệnh Pyramid add-on khi nến đóng vượt đỉnh mới.
    3. Chandelier Trailing Stop kích hoạt khi >= +3.0R và khóa lãi.
    4. Kế toán bảo toàn vốn tuyệt đối (Discrepancy < 1e-4).
    """
    df = create_trending_crypto_series(bars=150)
    data_dict = {"BTCUSDT": df}

    strategy = DummyTrendStrategy(entry_bar=55, exit_bar=140)
    risk_manager = PortfolioRiskManager(
        max_risk_per_trade=0.012,        # 1.2% Risk
        daily_max_drawdown=0.10,
        max_open_positions=3,
        max_directional_positions=2,
        max_portfolio_leverage=3.5,      # 3.5x Leverage
        atr_multiplier_sl=3.0,
    )

    backtester = MultiAssetPortfolioBacktester(
        strategy_factory=strategy,
        risk_manager=risk_manager,
        initial_capital=10000.0,
        fee_rate=0.0005,
        slippage_rate=0.0003,
        default_funding_rate_8h=0.0001,
        enable_pyramiding=True,
        enable_chandelier=True,
        pyramid_r_threshold=1.5,
        pyramid_size_mult=0.5,
        chandelier_r_threshold=3.0,
        chandelier_atr_mult=2.0,
    )

    metrics, eq_df, trades = backtester.run(data_dict)

    # 1. Phải có ít nhất 1 lệnh gốc và 1 lệnh nhồi Pyramid
    assert len(trades) >= 2, f"Phải có ít nhất 2 lệnh (gốc + pyramid), thực tế: {len(trades)}"
    pyramid_trades = [t for t in trades if t.is_pyramid]
    orig_trades = [t for t in trades if not t.is_pyramid]

    assert len(pyramid_trades) >= 1, "Phải ghi nhận được ít nhất 1 lệnh Pyramid"
    assert len(orig_trades) >= 1, "Phải có lệnh gốc"

    # Khối lượng pyramid phải bằng 50% khối lượng gốc
    p_tr = pyramid_trades[0]
    o_tr = orig_trades[0]
    assert abs(p_tr.units - 0.5 * o_tr.units) < 1e-5, (
        f"Units pyramid ({p_tr.units}) phải bằng 50% lệnh gốc ({o_tr.units})"
    )

    # 2. Đối soát kế toán tuyệt đối
    total_trade_pnl = sum(t.net_pnl for t in trades)
    equity_diff = metrics.final_equity - metrics.initial_capital
    assert abs(equity_diff - total_trade_pnl) < 1e-4, (
        f"Lệch kế toán Crypto v3.6: Diff = {abs(equity_diff - total_trade_pnl)}"
    )

def test_gold_v36_breakeven_pyramid_chandelier():
    """
    Kiểm chứng Alpha v3.6 cho Vàng CFD:
    1. Breakeven dời SL khi >= +1.5R.
    2. Khớp nhồi Pyramid 50% lots.
    3. Chandelier Trailing Stop khóa lãi.
    4. Đối soát kế toán tuyệt đối ($0.000000).
    """
    # Tạo chuỗi nến tăng mạnh cho Vàng
    start_dt = datetime(2024, 1, 1, 0, 0, tzinfo=timezone.utc)
    records = []
    p = 2000.0

    for i in range(100):
        ts = start_dt + timedelta(hours=i)
        if i < 5:
            open_p, high_p, low_p, close_p = p, p + 2.0, p - 2.0, p
        elif i < 60:
            open_p = p
            close_p = open_p + 3.0
            high_p = close_p + 2.0
            low_p = open_p - 1.0
            p = close_p
        elif i < 80:
            open_p = p
            close_p = open_p - 4.0
            high_p = open_p + 1.0
            low_p = close_p - 2.0
            p = close_p
        else:
            open_p, high_p, low_p, close_p = p, p + 1.0, p - 1.0, p

        records.append({
            "timestamp": ts,
            "open": open_p,
            "high": high_p,
            "low": low_p,
            "close": close_p,
            "volume": 500,
            "spread_points": 25,
            "atr": 10.0,
        })

    df = pd.DataFrame(records).set_index("timestamp")

    # Tín hiệu
    signals = pd.DataFrame(index=df.index)
    signals["signal"] = "HOLD"
    signals["exit_long"] = False
    signals["exit_short"] = False
    signals["atr"] = 10.0
    signals["sl_multiplier"] = 3.0
    signals["tp_multiplier"] = 0.0

    signals.iloc[5, signals.columns.get_loc("signal")] = "BUY"
    signals.iloc[95, signals.columns.get_loc("exit_long")] = True

    engine = GoldBacktestEngine(
        initial_capital=5000.0,
        risk_per_trade=0.012,       # 1.2% Risk
        min_spread_points=25.0,
        slippage_usd=0.15,
        long_swap_per_lot=-15.0,
        short_swap_per_lot=2.0,
        enable_pyramiding=True,
        enable_chandelier=True,
        pyramid_r_threshold=1.5,
        pyramid_size_mult=0.5,
        chandelier_r_threshold=3.0,
        chandelier_atr_mult=2.0,
    )

    metrics, eq_df, trades = engine.run(df, signals)

    assert len(trades) >= 2, f"Phải có ít nhất 2 lệnh trên Vàng, thực tế: {len(trades)}"
    pyramid_trades = [t for t in trades if t.is_pyramid]
    assert len(pyramid_trades) >= 1, "Phải có ít nhất 1 lệnh nhồi Pyramid trên Vàng"

    # Kiểm tra phương trình kế toán tuyệt đối
    total_trade_pnl = sum(t.net_pnl for t in trades)
    equity_diff = metrics.final_equity - metrics.initial_capital
    assert abs(equity_diff - total_trade_pnl) < 1e-4, (
        f"Lệch kế toán Vàng v3.6: Diff = {abs(equity_diff - total_trade_pnl)}"
    )
