import pytest
from datetime import datetime, timezone, timedelta
import pandas as pd
import numpy as np
from src.backtest.gold_scalp_engine import GoldScalpEngine

def create_synthetic_gold_15m_candles(num_bars: int = 150, base_price: float = 2000.0) -> pd.DataFrame:
    """Tạo chuỗi nến giả lập 15m XAU/USD."""
    start_dt = datetime(2023, 6, 1, 8, 0, tzinfo=timezone.utc)
    records = []
    price = base_price

    for i in range(num_bars):
        ts = start_dt + timedelta(minutes=15 * i)
        open_p = price
        high_p = open_p + 3.0
        low_p = open_p - 3.0
        close_p = open_p + 0.5
        price = close_p

        records.append({
            "timestamp": ts,
            "open": open_p,
            "high": high_p,
            "low": low_p,
            "close": close_p,
            "volume": 500,
            "spread_points": 25,
            "spread_usd": 0.25,
        })

    df = pd.DataFrame(records).set_index("timestamp")
    return df

def test_gold_scalp_accounting_zero_leak():
    """Kiểm tra đối soát kế toán $0.000000 trên engine Scalp Vàng."""
    engine = GoldScalpEngine(
        initial_capital=5000.0,
        risk_per_trade=0.004,
        slippage_usd=0.15,
        max_holding_bars=12,
    )

    df = create_synthetic_gold_15m_candles(num_bars=100, base_price=2000.0)

    signals = pd.DataFrame(index=df.index)
    signals["signal"] = "HOLD"
    signals["session_close"] = False
    signals["atr"] = 4.0
    signals["tp_price"] = 2015.0

    # Lệnh 1: Mua tại nến 5, TP tại 2015
    signals.iloc[5, signals.columns.get_loc("signal")] = "BUY"
    # Lệnh 2: Bán tại nến 35
    signals.iloc[35, signals.columns.get_loc("signal")] = "SELL"
    signals.iloc[35, signals.columns.get_loc("tp_price")] = 1985.0
    # Lệnh 3: Mua tại nến 95 -> chỉ giữ được 5 nến (< 12 max_bars) nên bị END_OF_DATA
    signals.iloc[95, signals.columns.get_loc("signal")] = "BUY"
    signals.iloc[95, signals.columns.get_loc("tp_price")] = 2080.0

    metrics, equity_df, trades = engine.run(df, signals)

    assert len(trades) >= 2
    assert trades[-1].exit_reason == "END_OF_DATA"

    # Kiểm tra phương trình bảo toàn kế toán
    total_pnl = sum(t.net_pnl for t in trades)
    equity_change = metrics.final_equity - metrics.initial_capital
    disc = abs(equity_change - total_pnl)

    assert disc < 1e-6, f"Kế toán bị lệch: Equity Change = {equity_change}, Sum PnL = {total_pnl}, Diff = {disc}"
    assert abs(equity_df["equity"].iloc[-1] - metrics.final_equity) < 1e-6

def test_gold_scalp_tp_zero_slippage():
    """Kiểm tra lệnh Take Profit (Limit) được hưởng 0 slippage."""
    engine = GoldScalpEngine(
        initial_capital=5000.0,
        risk_per_trade=0.004,
        slippage_usd=0.15,
    )

    # Tạo nến: nến 0 sinh tín hiệu, nến 1 khớp lệnh, nến 2 chạm thẳng TP
    start_dt = datetime(2023, 6, 1, 10, 0, tzinfo=timezone.utc)
    records = [
        {"timestamp": start_dt, "open": 2000.0, "high": 2002.0, "low": 1998.0, "close": 2000.0, "volume": 100, "spread_points": 25, "spread_usd": 0.25},
        {"timestamp": start_dt + timedelta(minutes=15), "open": 2000.0, "high": 2003.0, "low": 1999.0, "close": 2001.0, "volume": 100, "spread_points": 25, "spread_usd": 0.25},
        {"timestamp": start_dt + timedelta(minutes=30), "open": 2001.0, "high": 2025.0, "low": 2000.0, "close": 2020.0, "volume": 100, "spread_points": 25, "spread_usd": 0.25},
    ]
    df = pd.DataFrame(records).set_index("timestamp")

    signals = pd.DataFrame(index=df.index)
    signals["signal"] = "HOLD"
    signals["session_close"] = False
    signals["atr"] = 4.0
    signals["tp_price"] = 2010.0

    # Vào lệnh BUY ở nến 0, khớp tại Open nến 1, nến 2 chạm High 2025 >= TP 2010
    signals.iloc[0, signals.columns.get_loc("signal")] = "BUY"

    metrics, equity_df, trades = engine.run(df, signals)
    assert len(trades) == 1
    t = trades[0]
    assert t.exit_reason == "TAKE_PROFIT"
    # Exit price đúng bằng TP = 2010.0 (không bị trừ $0.15 slippage)
    assert t.exit_price == 2010.0
    # Slippage chỉ chịu 1 lần ở chiều vào (entry)
    expected_entry_slippage = 0.15 * t.units
    assert abs(t.slippage_cost - expected_entry_slippage) < 1e-4

def test_gold_scalp_time_stop():
    """Kiểm tra Time-Stop tự động thoát lệnh sau 12 nến 15m (3 giờ)."""
    engine = GoldScalpEngine(
        initial_capital=5000.0,
        risk_per_trade=0.004,
        max_holding_bars=12,
    )

    # 20 nến giá đi ngang không chạm TP/SL
    start_dt = datetime(2023, 6, 1, 10, 0, tzinfo=timezone.utc)
    records = []
    for i in range(20):
        records.append({
            "timestamp": start_dt + timedelta(minutes=15 * i),
            "open": 2000.0, "high": 2001.0, "low": 1999.0, "close": 2000.0,
            "volume": 100, "spread_points": 25, "spread_usd": 0.25
        })
    df = pd.DataFrame(records).set_index("timestamp")

    signals = pd.DataFrame(index=df.index)
    signals["signal"] = "HOLD"
    signals["session_close"] = False
    signals["atr"] = 4.0
    signals["tp_price"] = 2050.0 # Quá xa

    signals.iloc[0, signals.columns.get_loc("signal")] = "BUY"

    metrics, equity_df, trades = engine.run(df, signals)
    assert len(trades) == 1
    t = trades[0]
    assert t.exit_reason == "TIME_STOP"
    assert t.bars_held == 12
