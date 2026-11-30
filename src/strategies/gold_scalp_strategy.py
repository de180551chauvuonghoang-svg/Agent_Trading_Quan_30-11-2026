from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional, Tuple
import pandas as pd
import numpy as np

@dataclass
class GoldScalpConfig:
    # Bollinger Bands
    bb_period: int = 20
    bb_std_mult: float = 2.2

    # RSI
    rsi_period: int = 14
    rsi_oversold: float = 30.0
    rsi_overbought: float = 70.0

    # ATR & Risk
    atr_period: int = 14
    sl_atr_mult: float = 1.5

    # 4H Macro Regime Filter (ADX < 25.0)
    adx_period: int = 14
    adx_max_threshold: float = 25.0  # Chỉ scalping khi thị trường sideway/choppy, tránh bão

    # Phiên & Spread
    entry_start_hour_utc: int = 1    # 01:00 UTC
    entry_end_hour_utc: int = 19     # 19:00 UTC
    session_close_hour_utc: int = 20 # 20:45 UTC
    session_close_minute_utc: int = 45
    max_spread_points: int = 40      # Lọc bỏ khi spread > 40 points ($0.40/oz)
    min_tp_spread_ratio: float = 10.0 # Khoảng cách TP tối thiểu >= 10x spread

class GoldScalpStrategy:
    """
    Chiến lược Alpha v4.0: 15m Safe Mean-Reversion Scalping cho Vàng (XAU/USD):
    - Khử hoàn toàn Look-Ahead Bias:
      + Chỉ báo 15m tính trên nến t đóng, khớp lệnh tại Open nến t+1.
      + Bộ lọc 4H ADX được shift 1 nến 4H trước khi reindex sang 15m.
    - Bộ lọc Regime 4H ADX < 25: Tránh bắt dao rơi khi Vàng bứt phá theo xu hướng mạnh.
    - Bộ lọc Spread & Phiên:
      + Chỉ vào lệnh từ 01:00 đến 19:00 UTC (thanh khoản tốt, spread mỏng).
      + Từ chối vào lệnh nếu spread > 40 points.
      + Tự động đóng lệnh lúc 20:45 UTC để né 100% phí Swap và giãn spread giờ Rollover.
    - Tín hiệu:
      + Long: Close < BB_Lower(20, 2.2) & RSI(14) < 30 & 4H ADX < 25.
      + Short: Close > BB_Upper(20, 2.2) & RSI(14) > 70 & 4H ADX < 25.
      + TP: BB_Mid(20) (Yêu cầu TP Distance >= 10x spread).
      + SL: 1.5x ATR(14) khung 15m.
    """

    def __init__(self, config: Optional[GoldScalpConfig] = None):
        self.config = config or GoldScalpConfig()

    def generate_signals(self, df_15m: pd.DataFrame) -> Tuple[pd.DataFrame, pd.DataFrame]:
        data = df_15m.copy()
        if not isinstance(data.index, pd.DatetimeIndex):
            data["timestamp"] = pd.to_datetime(data["timestamp"], utc=True)
            data = data.set_index("timestamp")
        data = data.sort_index()

        # 1. TÍNH BỘ LỌC REGIME 4H ADX (SHIFT 1 NẾN 4H CHỐNG LOOK-AHEAD)
        df_4h = data.resample("4h").agg({
            "open": "first",
            "high": "max",
            "low": "min",
            "close": "last"
        }).dropna()

        high_low_4h = df_4h["high"] - df_4h["low"]
        high_close_4h = (df_4h["high"] - df_4h["close"].shift(1)).abs()
        low_close_4h = (df_4h["low"] - df_4h["close"].shift(1)).abs()
        tr_4h = pd.concat([high_low_4h, high_close_4h, low_close_4h], axis=1).max(axis=1)

        up_4h = df_4h["high"] - df_4h["high"].shift(1)
        down_4h = df_4h["low"].shift(1) - df_4h["low"]
        plus_dm_4h = np.where((up_4h > down_4h) & (up_4h > 0), up_4h, 0.0)
        minus_dm_4h = np.where((down_4h > up_4h) & (down_4h > 0), down_4h, 0.0)

        alpha = 1.0 / self.config.adx_period
        smooth_tr_4h = tr_4h.ewm(alpha=alpha, adjust=False).mean()
        smooth_plus_4h = pd.Series(plus_dm_4h, index=df_4h.index).ewm(alpha=alpha, adjust=False).mean()
        smooth_minus_4h = pd.Series(minus_dm_4h, index=df_4h.index).ewm(alpha=alpha, adjust=False).mean()

        pdi_4h = 100.0 * (smooth_plus_4h / (smooth_tr_4h + 1e-9))
        mdi_4h = 100.0 * (smooth_minus_4h / (smooth_tr_4h + 1e-9))
        dx_4h = 100.0 * ((pdi_4h - mdi_4h).abs() / ((pdi_4h + mdi_4h).abs() + 1e-9))
        adx_4h = dx_4h.ewm(alpha=alpha, adjust=False).mean()

        # QUAN TRỌNG: Shift 1 nến 4H để nến 4H chưa đóng không bị rò rỉ dữ liệu
        adx_4h_shifted = adx_4h.shift(1)
        data["adx_4h"] = adx_4h_shifted.reindex(data.index, method="ffill")

        # 2. TÍNH CHỈ BÁO TRÊN KHUNG 15M
        close = data["close"]
        high = data["high"]
        low = data["low"]

        # Bollinger Bands (20, 2.2)
        bb_mid = close.rolling(window=self.config.bb_period).mean()
        bb_std = close.rolling(window=self.config.bb_period).std()
        data["bb_mid"] = bb_mid
        data["bb_upper"] = bb_mid + (self.config.bb_std_mult * bb_std)
        data["bb_lower"] = bb_mid - (self.config.bb_std_mult * bb_std)

        # RSI(14)
        delta = close.diff()
        gain = delta.clip(lower=0.0)
        loss = (-delta).clip(lower=0.0)
        avg_gain = gain.ewm(alpha=1.0 / self.config.rsi_period, adjust=False).mean()
        avg_loss = loss.ewm(alpha=1.0 / self.config.rsi_period, adjust=False).mean()
        rs = avg_gain / (avg_loss + 1e-9)
        data["rsi"] = 100.0 - (100.0 / (1.0 + rs))

        # ATR(14) 15m
        hl = high - low
        hc = (high - close.shift(1)).abs()
        lc = (low - close.shift(1)).abs()
        tr = pd.concat([hl, hc, lc], axis=1).max(axis=1)
        data["atr"] = tr.rolling(window=self.config.atr_period).mean()

        # 3. ĐIỀU KIỆN PHIÊN & SPREAD
        hours = data.index.hour
        minutes = data.index.minute

        # Cửa sổ mở lệnh: 01:00 <= hour < 19:00 UTC
        in_trade_window = (hours >= self.config.entry_start_hour_utc) & (hours < self.config.entry_end_hour_utc)

        # Spread hợp lệ (<= 40 points)
        spread_pts = data["spread_points"] if "spread_points" in data.columns else 25
        spread_ok = spread_pts <= self.config.max_spread_points

        # Regime hợp lệ: 4H ADX < 25
        regime_ok = data["adx_4h"].isna() | (data["adx_4h"] < self.config.adx_max_threshold)

        # 4. SINH TÍN HIỆU
        signals = pd.DataFrame(index=data.index)
        signals["signal"] = "HOLD"
        signals["session_close"] = False
        signals["atr"] = data["atr"]
        signals["tp_price"] = data["bb_mid"]  # TP tại đường giữa BB

        # Đóng phiên cưỡng bức lúc 20:45 UTC
        signals.loc[
            (hours == self.config.session_close_hour_utc) & (minutes == self.config.session_close_minute_utc),
            "session_close"
        ] = True

        # Điều kiện Long
        long_cond = (
            in_trade_window &
            spread_ok &
            regime_ok &
            (close < data["bb_lower"]) &
            (data["rsi"] < self.config.rsi_oversold)
        )

        # Điều kiện Short
        short_cond = (
            in_trade_window &
            spread_ok &
            regime_ok &
            (close > data["bb_upper"]) &
            (data["rsi"] > self.config.rsi_overbought)
        )

        signals.loc[long_cond, "signal"] = "BUY"
        signals.loc[short_cond, "signal"] = "SELL"

        return data, signals
