"""
Các bộ lọc Vi Cấu Trúc & Ngắt Mạch Biến Động (Alpha v3.9 — Microstructure & Volatility Guards):
1. Volatility Circuit Breaker (BNS Bipower Variation Jump Test + ATR3/ATR50 + Schmitt Trigger)
2. Dynamic Spread Guard & MT5 Rollover Filter
3. Stop Loss Deadband Step Constraint (0.1 * ATR)
"""

from datetime import datetime
import numpy as np
import pandas as pd


def compute_volatility_shock_series(
    df: pd.DataFrame,
    bns_window: int = 14,
    rho_trip: float = 2.5,
    rho_reset: float = 1.6,
    bns_trip: float = 0.35,
    reset_bars: int = 3,
) -> pd.Series:
    """
    Tính trạng thái khóa ngắt mạch biến động (Schmitt Trigger Hysteresis):
    - Kích hoạt khóa (True) khi:
      + rho_vol = ATR_3 / ATR_50 > 2.5 HOẶC
      + BNS Jump J_hat = max(0, (RV - BV) / RV) > 0.35
    - Chỉ mở khóa (False) khi rho_vol < 1.6 duy trì liên tục >= 3 nến đóng cửa.
    """
    if df is None or len(df) < 55:
        return pd.Series(False, index=df.index if df is not None else [])

    high_low = df["high"] - df["low"]
    high_close = (df["high"] - df["close"].shift(1)).abs()
    low_close = (df["low"] - df["close"].shift(1)).abs()
    tr = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)

    atr_3 = tr.rolling(window=3).mean()
    atr_50 = tr.rolling(window=50).mean()
    rho_vol = (atr_3 / (atr_50 + 1e-9)).fillna(1.0)

    # BNS Bipower Variation Jump Test
    log_ret = np.log(df["close"] / df["close"].shift(1)).fillna(0.0)
    rv = (log_ret ** 2).rolling(window=bns_window).sum()
    bv = (np.pi / 2.0) * (log_ret.abs() * log_ret.abs().shift(1)).rolling(window=bns_window).sum()
    j_hat = np.maximum(0.0, (rv - bv) / (rv + 1e-12)).fillna(0.0)

    # Schmitt Trigger state machine (Chống rung)
    locked = False
    calm_streak = 0
    states = np.zeros(len(df), dtype=bool)

    rho_vals = rho_vol.values
    j_vals = j_hat.values

    for i in range(len(df)):
        r_v = rho_vals[i]
        j_v = j_vals[i]

        if not locked:
            if r_v > rho_trip or j_v > bns_trip:
                locked = True
                calm_streak = 0
        else:
            if r_v < rho_reset and j_v <= bns_trip:
                calm_streak += 1
                if calm_streak >= reset_bars:
                    locked = False
                    calm_streak = 0
            else:
                calm_streak = 0

        states[i] = locked

    return pd.Series(states, index=df.index)


def is_rollover_window(ts: datetime) -> bool:
    """
    Kiểm tra khung giờ Rollover giãn spread (20:45 - 22:15 UTC / 03:45 - 05:15 UTC+7).
    Lưu ý: Với nến 4H mở lúc 20:00 UTC (từ 20:00 đến 23:59 UTC), giờ mở 20:00 chính là nến chứa Rollover.
    """
    if ts.hour == 21:
        return True
    if ts.hour == 20 and ts.minute >= 45:
        return True
    if ts.hour == 22 and ts.minute <= 15:
        return True
    return False


def apply_sl_deadband(
    new_sl: float,
    old_sl: float,
    atr: float,
    is_long: bool,
    deadband_atr_mult: float = 0.1,
) -> float:
    """
    Áp dụng bước đệm Deadband cho Stop Loss:
    - Chỉ cập nhật dời SL nếu:
      1. Cải thiện đúng chiều bảo vệ lãi (new_sl > old_sl với Long, new_sl < old_sl với Short)
      2. Khoảng cách |new_sl - old_sl| >= 0.1 * ATR
    """
    if old_sl <= 0 or atr <= 0:
        return new_sl

    if is_long:
        if new_sl <= old_sl:
            return old_sl
        if (new_sl - old_sl) < (deadband_atr_mult * atr):
            return old_sl
        return new_sl
    else:
        if new_sl >= old_sl:
            return old_sl
        if (old_sl - new_sl) < (deadband_atr_mult * atr):
            return old_sl
        return new_sl
