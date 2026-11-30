from dataclasses import dataclass
from typing import Optional
from enum import Enum
import pandas as pd
import numpy as np

class SignalType(str, Enum):
    BUY = "BUY"
    SELL = "SELL"
    HOLD = "HOLD"

class RegimeType(str, Enum):
    TRENDING = "TRENDING"
    CHOPPY = "CHOPPY"

@dataclass
class RegimeStrategyParameters:
    model_type: str = "OPTION_B"       # "OPTION_A" (EMA + Regime) hoặc "OPTION_B" (Donchian + Macro)
    resample_timeframe: str = "4h"     # Khung nến chính
    
    # 1. Macro Trend Filter (Daily EMA 200)
    use_macro_filter: bool = True      # Chỉ Long khi Giá > Daily EMA 200, Short khi Giá < Daily EMA 200
    macro_ema_period: int = 200        # Chu kỳ EMA khung ngày (1D)
    
    # 2. Regime Filter (ADX & Choppiness Index)
    regime_indicator: str = "ADX"      # "ADX" hoặc "CHOP" hoặc "NONE"
    adx_period: int = 14
    adx_threshold: float = 22.0        # ADX > 22 => Thị trường có xu hướng mạnh
    chop_period: int = 14
    chop_threshold: float = 55.0       # CHOP < 55 => Thị trường có xu hướng, > 61.8 => Thị trường đi ngang cưa chân bàn
    
    # 3. Tham số cho Option A: EMA Trend
    ema_fast: int = 21
    ema_slow: int = 55
    
    # 4. Tham số cho Option B: Donchian Breakout
    donchian_entry_period: int = 20    # Chu kỳ phá vỡ đỉnh/đáy để mở vị thế
    donchian_exit_period: int = 10     # Chu kỳ kênh thoát vị thế theo xu hướng
    
    # 5. Volatility & Risk
    atr_period: int = 14
    atr_multiplier_sl: float = 3.0     # Dừng lỗ ATR
    atr_multiplier_tp: float = 8.0     # Chốt lời ATR

class RegimeTrendStrategy:
    """
    Chiến lược Định lượng Regime-Aware Trend Following:
    - Loại trừ hoàn toàn Look-Ahead Bias: Dữ liệu nến t đóng mới tính toán, lệnh khớp ở Open nến t+1.
    - Bộ lọc vĩ mô Macro Daily EMA 200: Triệt tiêu whipsaw ngược dòng trong các chu kỳ Bear 2022 và Bull 2024.
    - Bộ lọc trạng thái thị trường Regime Filter (ADX / Choppiness): Đứng ngoài giữ tiền mặt khi thị trường sideway.
    - Hỗ trợ cả Option A (EMA Trend + Regime) và Option B (Donchian Channel Breakout + Macro).
    """
    def __init__(self, params: Optional[RegimeStrategyParameters] = None):
        self.params = params or RegimeStrategyParameters()

    def prepare_data(self, df: pd.DataFrame) -> pd.DataFrame:
        data = df.copy()
        if not isinstance(data.index, pd.DatetimeIndex):
            data["timestamp"] = pd.to_datetime(data["timestamp"], utc=True)
            data = data.set_index("timestamp")
        data = data.sort_index()

        # Resample khung chính (mặc định 4H)
        resampled = data.resample(self.params.resample_timeframe).agg({
            "open": "first",
            "high": "max",
            "low": "min",
            "close": "last",
            "volume": "sum",
            "quote_volume": "sum",
            "trades_count": "sum"
        }).dropna()

        # Tính toán Macro Trend Filter trên nến ngày (1D) nếu được bật
        if self.params.use_macro_filter:
            if "macro_daily_ema" in data.columns and not data["macro_daily_ema"].isna().all():
                resampled["macro_daily_ema"] = data["macro_daily_ema"].reindex(resampled.index, method="ffill")
            else:
                daily_df = data.resample("1D").agg({
                    "open": "first",
                    "high": "max",
                    "low": "min",
                    "close": "last"
                }).dropna()
                
                # Tính Daily EMA 200
                daily_ema = daily_df["close"].ewm(span=self.params.macro_ema_period, adjust=False).mean()
                # QUAN TRỌNG: Shift 1 ngày để chống Look-Ahead Bias (nến ngày hôm nay chưa đóng không được nhìn thấy)
                daily_ema_shifted = daily_ema.shift(1)
                
                # Reindex về khung resampled (4H) và forward-fill
                resampled["macro_daily_ema"] = daily_ema_shifted.reindex(resampled.index, method="ffill")
        else:
            resampled["macro_daily_ema"] = np.nan

        return resampled

    def compute_indicators(self, df: pd.DataFrame) -> pd.DataFrame:
        data = self.prepare_data(df)

        # 1. Average True Range (ATR)
        high_low = data["high"] - data["low"]
        high_close = (data["high"] - data["close"].shift(1)).abs()
        low_close = (data["low"] - data["close"].shift(1)).abs()
        true_range = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
        data["true_range"] = true_range
        data["atr"] = true_range.rolling(window=self.params.atr_period).mean()

        # 2. ADX (Average Directional Index)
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
        data["plus_di"] = plus_di
        data["minus_di"] = minus_di

        # 3. Choppiness Index (CHOP)
        sum_tr = true_range.rolling(window=self.params.chop_period).sum()
        max_high = data["high"].rolling(window=self.params.chop_period).max()
        min_low = data["low"].rolling(window=self.params.chop_period).min()
        data["chop"] = 100.0 * np.log10(sum_tr / (max_high - min_low + 1e-9)) / np.log10(self.params.chop_period)

        # 4. Xác định Regime Thị trường (Trending vs Choppy)
        if self.params.regime_indicator == "ADX":
            data["is_trending"] = data["adx"] >= self.params.adx_threshold
        elif self.params.regime_indicator == "CHOP":
            data["is_trending"] = data["chop"] <= self.params.chop_threshold
        else:
            data["is_trending"] = True

        # 5. EMA Indicators (Cho Option A)
        data["ema_fast"] = data["close"].ewm(span=self.params.ema_fast, adjust=False).mean()
        data["ema_slow"] = data["close"].ewm(span=self.params.ema_slow, adjust=False).mean()

        # 6. Donchian Channels (Cho Option B)
        # Shift(1) bắt buộc để giá nến hiện tại breakout qua đỉnh/đáy của các nến ĐÃ ĐÓNG trước đó
        data["donchian_high"] = data["high"].shift(1).rolling(window=self.params.donchian_entry_period).max()
        data["donchian_low"] = data["low"].shift(1).rolling(window=self.params.donchian_entry_period).min()
        data["donchian_exit_high"] = data["high"].shift(1).rolling(window=self.params.donchian_exit_period).max()
        data["donchian_exit_low"] = data["low"].shift(1).rolling(window=self.params.donchian_exit_period).min()

        return data

    def generate_signals(self, df: pd.DataFrame) -> pd.DataFrame:
        data = self.compute_indicators(df)
        data["signal"] = SignalType.HOLD.value
        data["exit_long"] = False
        data["exit_short"] = False

        close = data["close"]
        is_trending = data["is_trending"]

        # Điều kiện Macro Filter (nếu không có hoặc NaN thì cho phép qua)
        if self.params.use_macro_filter:
            macro_bullish = data["macro_daily_ema"].isna() | (close > data["macro_daily_ema"])
            macro_bearish = data["macro_daily_ema"].isna() | (close < data["macro_daily_ema"])
        else:
            macro_bullish = True
            macro_bearish = True

        if self.params.model_type == "OPTION_A":
            # OPTION A: EMA Trend + Regime Filter + Macro Filter
            ema_bull = data["ema_fast"] > data["ema_slow"]
            ema_bear = data["ema_fast"] < data["ema_slow"]
            was_bear = data["ema_fast"].shift(1) <= data["ema_slow"].shift(1)
            was_bull = data["ema_fast"].shift(1) >= data["ema_slow"].shift(1)

            long_entry = ema_bull & was_bear & is_trending & macro_bullish
            short_entry = ema_bear & was_bull & is_trending & macro_bearish

            data.loc[long_entry, "signal"] = SignalType.BUY.value
            data.loc[short_entry, "signal"] = SignalType.SELL.value

        elif self.params.model_type == "OPTION_B":
            # OPTION B: Donchian Channel Breakout + Macro Filter + Regime Filter
            # Breakout: Giá Close vượt qua đỉnh N nến trước đó
            breakout_high = close > data["donchian_high"]
            was_below_high = close.shift(1) <= data["donchian_high"].shift(1)
            long_entry = breakout_high & was_below_high & macro_bullish & is_trending

            # Breakdown: Giá Close thủng đáy N nến trước đó
            breakdown_low = close < data["donchian_low"]
            was_above_low = close.shift(1) >= data["donchian_low"].shift(1)
            short_entry = breakdown_low & was_above_low & macro_bearish & is_trending

            data.loc[long_entry, "signal"] = SignalType.BUY.value
            data.loc[short_entry, "signal"] = SignalType.SELL.value

            # Thoát vị thế theo kênh Donchian Exit (lưu thành cột boolean riêng)
            data["exit_long"] = close < data["donchian_exit_low"]
            data["exit_short"] = close > data["donchian_exit_high"]

        return data
