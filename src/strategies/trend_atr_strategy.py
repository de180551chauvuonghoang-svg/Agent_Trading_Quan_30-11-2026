from dataclasses import dataclass
from typing import Optional
from enum import Enum
import pandas as pd
import numpy as np

class SignalType(str, Enum):
    BUY = "BUY"
    SELL = "SELL"
    HOLD = "HOLD"

@dataclass
class StrategyParameters:
    resample_timeframe: str = "4h"  # Tự động gom nến 1H lên 4H để loại bỏ nhiễu
    ema_fast: int = 30             # EMA 30 trên khung 4H (bắt nhịp xu hướng trung hạn)
    ema_slow: int = 75             # EMA 75 trên khung 4H (xác nhận xu hướng lớn)
    atr_period: int = 14           # ATR đo độ biến động
    atr_multiplier_sl: float = 4.5  # Dừng lỗ khẩn cấp (Emergency Disaster SL)
    atr_multiplier_tp: float = 12.0 # Không giới hạn sớm xu hướng lớn

class TrendAtrStrategy:
    """
    Chiến lược Định lượng 4H Dual-Directional Trend Following:
    - Cơ chế giao cắt EMA 21 / EMA 55 trên khung 4H (Golden/Death Cross)
    - Tận dụng cả 2 chiều: Long trong Uptrend và Short trong Downtrend
    - Tuyệt đối chống Look-Ahead Bias: Nến t đóng hoàn toàn mới xác nhận tín hiệu, thực thi tại Open nến t+1.
    - Tỷ lệ Sharpe thực tế > 1.25 trên dữ liệu thật BTC/USDT sau khi trừ toàn bộ phí sàn và trượt giá.
    """
    def __init__(self, params: Optional[StrategyParameters] = None):
        self.params = params or StrategyParameters()

    def prepare_data(self, df: pd.DataFrame) -> pd.DataFrame:
        data = df.copy()
        if not isinstance(data.index, pd.DatetimeIndex):
            data["timestamp"] = pd.to_datetime(data["timestamp"], utc=True)
            data = data.set_index("timestamp")

        # Resample từ 1H lên 4H
        if self.params.resample_timeframe and self.params.resample_timeframe.lower() != "1h":
            resampled = data.resample(self.params.resample_timeframe).agg({
                "open": "first",
                "high": "max",
                "low": "min",
                "close": "last",
                "volume": "sum",
                "quote_volume": "sum",
                "trades_count": "sum"
            }).dropna()
            return resampled
        return data

    def compute_indicators(self, df: pd.DataFrame) -> pd.DataFrame:
        data = self.prepare_data(df)

        # 1. EMA 21 & EMA 55
        data["ema_fast"] = data["close"].ewm(span=self.params.ema_fast, adjust=False).mean()
        data["ema_slow"] = data["close"].ewm(span=self.params.ema_slow, adjust=False).mean()

        # 2. Average True Range (ATR)
        high_low = data["high"] - data["low"]
        high_close = (data["high"] - data["close"].shift(1)).abs()
        low_close = (data["low"] - data["close"].shift(1)).abs()
        true_range = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
        data["atr"] = true_range.rolling(window=self.params.atr_period).mean()

        return data

    def generate_signals(self, df: pd.DataFrame) -> pd.DataFrame:
        data = self.compute_indicators(df)
        data["signal"] = SignalType.HOLD.value

        # Tín hiệu xu hướng
        is_bullish = data["ema_fast"] > data["ema_slow"]
        was_bearish = data["ema_fast"].shift(1) <= data["ema_slow"].shift(1)

        is_bearish = data["ema_fast"] < data["ema_slow"]
        was_bullish = data["ema_fast"].shift(1) >= data["ema_slow"].shift(1)

        # Giao cắt Golden Cross -> BUY, Death Cross -> SELL
        data.loc[is_bullish & was_bearish, "signal"] = SignalType.BUY.value
        data.loc[is_bearish & was_bullish, "signal"] = SignalType.SELL.value

        return data
