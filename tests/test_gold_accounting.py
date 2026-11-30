import pytest
from datetime import datetime, timezone, timedelta
import pandas as pd
import numpy as np
from src.backtest.gold_engine import GoldBacktestEngine

def create_synthetic_gold_candles(num_bars: int = 100, base_price: float = 2000.0) -> pd.DataFrame:
    """Tạo chuỗi nến giả lập XAU/USD 1H với đầy đủ spread."""
    start_dt = datetime(2023, 5, 1, 0, 0, tzinfo=timezone.utc)
    records = []
    price = base_price

    for i in range(num_bars):
        ts = start_dt + timedelta(hours=i)
        # Giá dao động nhẹ
        open_p = price
        high_p = open_p + 5.0
        low_p = open_p - 4.0
        close_p = open_p + 1.0
        price = close_p

        records.append({
            "timestamp": ts,
            "open": open_p,
            "high": high_p,
            "low": low_p,
            "close": close_p,
            "volume": 1000,
            "spread_points": 25,
            "spread_usd": 0.25,
        })

    df = pd.DataFrame(records).set_index("timestamp")
    return df

def test_gold_accounting_zero_leak():
    """Kiểm tra đối soát kế toán sai số $0.000000 giữa Final Equity và Tổng Net PnL."""
    engine = GoldBacktestEngine(
        initial_capital=5000.0,
        risk_per_trade=0.01,
        min_spread_points=25.0,
        slippage_usd=0.15,
        long_swap_per_lot=-15.0,
        short_swap_per_lot=2.0
    )

    df = create_synthetic_gold_candles(num_bars=120, base_price=2000.0)
    
    # Tạo tín hiệu giả lập:
    # Nến 5: Mua (BUY)
    # Nến 30: Đóng lệnh BUY
    # Nến 40: Bán (SELL)
    # Nến 70: Đóng lệnh SELL
    # Nến 80: Mua (BUY) -> Giữ đến cuối nến 119 bị END_OF_DATA
    signals = pd.DataFrame(index=df.index)
    signals["signal"] = "HOLD"
    signals["exit_long"] = False
    signals["exit_short"] = False
    signals["atr"] = 10.0
    signals["sl_multiplier"] = 3.0
    signals["tp_multiplier"] = 0.0

    signals.iloc[5, signals.columns.get_loc("signal")] = "BUY"
    signals.iloc[30, signals.columns.get_loc("exit_long")] = True

    signals.iloc[40, signals.columns.get_loc("signal")] = "SELL"
    signals.iloc[70, signals.columns.get_loc("exit_short")] = True

    signals.iloc[80, signals.columns.get_loc("signal")] = "BUY"
    # Lệnh cuối để mở cho END_OF_DATA tự động tất toán

    metrics, equity_df, trades = engine.run(df, signals)

    assert len(trades) == 3, "Phải có đúng 3 lệnh được thực hiện (2 đóng thường + 1 END_OF_DATA)"
    assert trades[-1].exit_reason == "END_OF_DATA", "Lệnh cuối cùng phải đóng do END_OF_DATA"

    # Kiểm tra phương trình kế toán tuyệt đối
    total_trade_pnl = sum(t.net_pnl for t in trades)
    equity_change = metrics.final_equity - metrics.initial_capital
    discrepancy = abs(equity_change - total_trade_pnl)

    assert discrepancy < 1e-6, f"Kế toán bị lệch: Equity Change = {equity_change}, Sum PnL = {total_trade_pnl}, Diff = {discrepancy}"
    assert abs(equity_df["equity"].iloc[-1] - metrics.final_equity) < 1e-6, "Equity tại nến cuối cùng phải khớp với final_equity"

def test_gold_triple_swap_wednesday():
    """Kiểm tra tính đúng Triple Swap khi giữ lệnh qua 22:00 UTC ngày thứ Tư."""
    engine = GoldBacktestEngine(
        initial_capital=5000.0,
        risk_per_trade=0.01,
        long_swap_per_lot=-15.0,
        short_swap_per_lot=2.0
    )

    # 2023-05-03 là Thứ Tư (Wednesday)
    # Bắt đầu lúc 2023-05-03 10:00 UTC đến 2023-05-04 02:00 UTC (qua mốc 22:00 UTC Thứ Tư)
    start_dt = datetime(2023, 5, 3, 10, 0, tzinfo=timezone.utc)
    records = []
    for i in range(20):
        ts = start_dt + timedelta(hours=i)
        records.append({
            "timestamp": ts,
            "open": 2000.0,
            "high": 2005.0,
            "low": 1995.0,
            "close": 2000.0,
            "volume": 1000,
            "spread_points": 25,
            "spread_usd": 0.25,
        })
    df = pd.DataFrame(records).set_index("timestamp")

    signals = pd.DataFrame(index=df.index)
    signals["signal"] = "HOLD"
    signals["exit_long"] = False
    signals["exit_short"] = False
    signals["atr"] = 10.0
    signals["sl_multiplier"] = 3.0
    signals["tp_multiplier"] = 0.0

    # Mở lệnh BUY ở nến 2
    signals.iloc[2, signals.columns.get_loc("signal")] = "BUY"
    # Đóng ở nến 15 (sau 22:00 UTC)
    signals.iloc[15, signals.columns.get_loc("exit_long")] = True

    metrics, equity_df, trades = engine.run(df, signals)

    assert len(trades) == 1
    trade = trades[0]
    # Vào thứ Tư, swap nhân 3: long_swap_per_lot (-$15.0) * 3 = -$45.0 / lot
    expected_swap_cost = 15.0 * 3.0 * trade.lots
    assert abs(trade.swap_cost - expected_swap_cost) < 1e-4, f"Swap cost {trade.swap_cost} phải x3 vào thứ Tư ({expected_swap_cost})"
