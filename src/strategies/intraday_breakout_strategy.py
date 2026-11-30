from dataclasses import dataclass
from typing import Optional, Dict, Any
from enum import Enum
import pandas as pd
import numpy as np

class SignalType(str, Enum):
    BUY = "BUY"
    SELL = "SELL"
    HOLD = "HOLD"

@dataclass
class IntradayStrategyParameters:
    model_type: str = "OPTION_1"        # "OPTION_1" (Donchian Breakout 1H) hoặc "OPTION_2" (Keltner Volatility Breakout 1H)
    
    # 1. Macro Trend Filter (khung 4H hoặc 1D)
    use_macro_filter: bool = True
    macro_timeframe: str = "4h"          # "4h" hoặc "1D"
    macro_ema_period: int = 200
    
    # 2. Regime Filter (ADX & Volatility Expansion)
    use_adx_filter: bool = True
    adx_period: int = 14
    adx_threshold: float = 20.0
    use_volatility_expansion: bool = False # ATR > SMA(ATR, 20)
    
    # 3. Tham số Option 1: Donchian 1H
    donchian_entry_period: int = 24     # Chu kỳ phá vỡ đỉnh/đáy 1H (ví dụ 24 bars = 1 ngày)
    donchian_exit_period: int = 12      # Chu kỳ kênh thoát 1H (ví dụ 12 bars = nửa ngày)
    
    # 4. Tham số Option 2: Keltner Channel Breakout 1H
    keltner_ema_period: int = 20
    keltner_atr_multiplier: float = 1.5 # Giá vượt EMA20 + 1.5 * ATR
    use_volume_filter: bool = True
    volume_multiplier: float = 1.2      # Volume > 1.2 * SMA(Volume, 20)
    
    # 5. Dừng lỗ & Chốt lời ATR
    atr_period: int = 14
    atr_multiplier_sl: float = 2.5      # Dừng lỗ 2.5x ATR trên khung 1H
    atr_multiplier_tp: float = 6.0      # Chốt lời khẩn cấp (nếu không thoát theo kênh)

class IntradayBreakoutStrategy:
    """
    Chiến lược Intraday 1H Breakout chuyên dụng cho Multi-Asset Portfolio:
    - Chạy trực tiếp trên nến 1H, tăng tần suất giao dịch lên 200 - 400+ lệnh/năm.
    - Bộ lọc Macro (4H/1D EMA 200 shifted 1 bar) loại bỏ 100% look-ahead bias và lọc ngược sóng lớn.
    - Bộ lọc trạng thái thị trường (ADX 14 >= 20 hoặc Volatility Expansion).
    - Hỗ trợ cả Option 1 (Donchian 1H) và Option 2 (Keltner Volatility Breakout 1H).
    """
    def __init__(self, params: Optional[IntradayStrategyParameters] = None):
        self.params = params or IntradayStrategyParameters()

    def prepare_data(self, df: pd.DataFrame) -> pd.DataFrame:
        data = df.copy()
        if not isinstance(data.index, pd.DatetimeIndex):
            data["timestamp"] = pd.to_datetime(data["timestamp"], utc=True)
            data = data.set_index("timestamp")
        data = data.sort_index()

        # Tính Macro EMA 200 trên khung nến lớn hơn (4H hoặc 1D)
        if self.params.use_macro_filter:
            macro_df = data.resample(self.params.macro_timeframe).agg({
                "open": "first",
                "high": "max",
                "low": "min",
                "close": "last"
            }).dropna()
            
            macro_ema = macro_df["close"].ewm(span=self.params.macro_ema_period, adjust=False).mean()
            # Bắt buộc shift 1 bar để chống Look-Ahead Bias
            macro_ema_shifted = macro_ema.shift(1)
            data["macro_ema"] = macro_ema_shifted.reindex(data.index, method="ffill")
        else:
            data["macro_ema"] = np.nan

        return data

    def compute_indicators(self, df: pd.DataFrame) -> pd.DataFrame:
        data = self.prepare_data(df)

        # 1. Average True Range (ATR)
        high_low = data["high"] - data["low"]
        high_close = (data["high"] - data["close"].shift(1)).abs()
        low_close = (data["low"] - data["close"].shift(1)).abs()
        true_range = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
        data["true_range"] = true_range
        data["atr"] = true_range.rolling(window=self.params.atr_period).mean()

        # 2. ADX
        up_move = data["high"] - data["high"].shift(1)
        down_move = data["low"].shift(1) - data["low"]

        plus_dm = np.where((up_move > down_move) & (up_move > 0), up_move, 0.0)
        minus_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0.0)

        alpha = 1.0 / self.params.adx_period
        smooth_tr = true_range.ewm(alpha=alpha, adjust=False).mean()
        smooth_plus_dm = pd.Series(plus_dm, index=data.index).ewm(alpha=alpha, adjust=False).mean()
        smooth_minus_dm = pd.Series(minus_dm, index=data.index).ewm(alpha=alpha, adjust=False).mean()

        plus_di = 100.0 * (smooth_plus_dm / (smooth_tr + 1e-9))
        minus_di = 100.0 * (smooth_minus_dm / (smooth_tr + 1e-9))

        dx = 100.0 * ((plus_di - minus_di).abs() / (plus_di + minus_di + 1e-9))
        data["adx"] = dx.ewm(alpha=alpha, adjust=False).mean()

        # 3. Volatility Expansion Filter: ATR > SMA(ATR, 20)
        atr_sma = data["atr"].rolling(window=20).mean()
        data["vol_expansion"] = data["atr"] > atr_sma

        # 4. Option 1 Indicators: Donchian Channels (Shift 1 bar để chống Look-Ahead)
        data["donchian_high"] = data["high"].shift(1).rolling(window=self.params.donchian_entry_period).max()
        data["donchian_low"] = data["low"].shift(1).rolling(window=self.params.donchian_entry_period).min()
        data["donchian_exit_high"] = data["high"].shift(1).rolling(window=self.params.donchian_exit_period).max()
        data["donchian_exit_low"] = data["low"].shift(1).rolling(window=self.params.donchian_exit_period).min()

        # 5. Option 2 Indicators: Keltner Channels + Volume
        k_ema = data["close"].ewm(span=self.params.keltner_ema_period, adjust=False).mean()
        data["keltner_mid"] = k_ema
        data["keltner_upper"] = k_ema + self.params.keltner_atr_multiplier * data["atr"]
        data["keltner_lower"] = k_ema - self.params.keltner_atr_multiplier * data["atr"]

        volume_sma = data["volume"].rolling(window=20).mean()
        data["volume_surge"] = data["volume"] > (self.params.volume_multiplier * volume_sma)

        return data

    def generate_signals(self, df: pd.DataFrame) -> pd.DataFrame:
        data = self.compute_indicators(df)
        data["signal"] = SignalType.HOLD.value
        data["exit_long"] = False
        data["exit_short"] = False

        close = data["close"]

        # Macro Trend Filter
        if self.params.use_macro_filter:
            macro_bullish = data["macro_ema"].isna() | (close > data["macro_ema"])
            macro_bearish = data["macro_ema"].isna() | (close < data["macro_ema"])
        else:
            macro_bullish = True
            macro_bearish = True

        # Regime Filter
        is_trending = True
        if self.params.use_adx_filter:
            is_trending = is_trending & (data["adx"] >= self.params.adx_threshold)
        if self.params.use_volatility_expansion:
            is_trending = is_trending & data["vol_expansion"]

        if self.params.model_type == "OPTION_1":
            # OPTION 1: 1H Donchian Breakout
            breakout_high = close > data["donchian_high"]
            was_below_high = close.shift(1) <= data["donchian_high"].shift(1)
            long_entry = breakout_high & was_below_high & macro_bullish & is_trending

            breakdown_low = close < data["donchian_low"]
            was_above_low = close.shift(1) >= data["donchian_low"].shift(1)
            short_entry = breakdown_low & was_above_low & macro_bearish & is_trending

            data.loc[long_entry, "signal"] = SignalType.BUY.value
            data.loc[short_entry, "signal"] = SignalType.SELL.value

            data["exit_long"] = close < data["donchian_exit_low"]
            data["exit_short"] = close > data["donchian_exit_high"]

        elif self.params.model_type == "OPTION_2":
            # OPTION 2: 1H Keltner Volatility Breakout + Volume Surge
            vol_ok = data["volume_surge"] if self.params.use_volume_filter else True

            kelt_break_up = (close > data["keltner_upper"]) & (close.shift(1) <= data["keltner_upper"].shift(1))
            kelt_break_down = (close < data["keltner_lower"]) & (close.shift(1) >= data["keltner_lower"].shift(1))

            long_entry = kelt_break_up & vol_ok & macro_bullish & is_trending
            short_entry = kelt_break_down & vol_ok & macro_bearish & is_trending

            data.loc[long_entry, "signal"] = SignalType.BUY.value
            data.loc[short_entry, "signal"] = SignalType.SELL.value

            # Thoát vị thế khi nến đóng cắt qua đường giữa EMA 20
            data["exit_long"] = close < data["keltner_mid"]
            data["exit_short"] = close > data["keltner_mid"]

        return data
