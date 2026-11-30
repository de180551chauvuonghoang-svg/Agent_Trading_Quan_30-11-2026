from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from typing import Optional, Dict, Any, Tuple
import pandas as pd
import numpy as np

class GoldStrategyType(str, Enum):
    OPTION_A_4H_DONCHIAN = "OPTION_A_4H_DONCHIAN"
    OPTION_B_SESSION_BREAKOUT = "OPTION_B_SESSION_BREAKOUT"

@dataclass
class GoldStrategyConfig:
    strategy_type: GoldStrategyType = GoldStrategyType.OPTION_A_4H_DONCHIAN
    
    # Tham số Option A (4H Donchian + Macro + Regime)
    donchian_entry_period: int = 20
    donchian_exit_period: int = 10
    adx_period: int = 14
    adx_threshold: float = 20.0
    macro_ema_period: int = 200
    atr_period: int = 14
    sl_multiplier: float = 3.0
    tp_multiplier: float = 0.0      # 0.0 = để trailing theo Donchian Exit Channel

    # Tham số Option B (1H Asian Session Breakout)
    asian_start_hour_utc: int = 0
    asian_end_hour_utc: int = 7     # Giờ 00:00 - 06:59 UTC
    trade_start_hour_utc: int = 7   # Mở phiên London lúc 07:00 UTC
    trade_end_hour_utc: int = 17    # Hết phiên giao dịch chính lúc 17:00 UTC
    session_close_hour_utc: int = 21 # Đóng cưỡng bức lúc 21:00 UTC trước Rollover 22:00
    session_sl_atr_mult: float = 2.0
    session_tp_atr_mult: float = 4.0
    use_macro_filter: bool = True

class GoldStrategy:
    """
    Module Chiến lược Định lượng cho thị trường Vàng (XAU/USD):
    100% Chống Look-Ahead Bias: Lệnh chỉ sinh sau khi nến t đóng, khớp ở Open nến t+1.
    
    - Option A: 4H Regime Trend Following (Donchian 20/10 + Daily EMA 200 + ADX 20).
    - Option B: 1H Asian Session Breakout (Breakout biên độ Á vào phiên London/NY, 
                đóng vị thế trước 22:00 UTC để triệt tiêu hoàn toàn phí Swap qua đêm).
    """

    def __init__(self, config: Optional[GoldStrategyConfig] = None):
        self.config = config or GoldStrategyConfig()

    def generate_signals(self, df_1h: pd.DataFrame) -> Tuple[pd.DataFrame, pd.DataFrame]:
        """
        Sinh tín hiệu dựa trên cấu hình:
        Trả về: (eval_df, signals_df)
        - eval_df: DataFrame nến dùng để backtest (4H cho Option A, 1H cho Option B).
        - signals_df: DataFrame chứa các cột 'signal', 'exit_long', 'exit_short', 'session_close', 'atr'.
        """
        if self.config.strategy_type == GoldStrategyType.OPTION_A_4H_DONCHIAN:
            return self._generate_option_a_4h(df_1h)
        else:
            return self._generate_option_b_session(df_1h)

    def _generate_option_a_4h(self, df_1h: pd.DataFrame) -> Tuple[pd.DataFrame, pd.DataFrame]:
        """Option A: 4H Donchian Channel Breakout + Macro Daily EMA 200 + ADX 20."""
        data = df_1h.copy()
        if not isinstance(data.index, pd.DatetimeIndex):
            data["timestamp"] = pd.to_datetime(data["timestamp"], utc=True)
            data = data.set_index("timestamp")
        data = data.sort_index()

        # 1. Resample sang khung 4H
        resample_dict = {
            "open": "first",
            "high": "max",
            "low": "min",
            "close": "last",
            "volume": "sum",
            "spread_points": "mean",
            "spread_usd": "mean",
        }
        # Chỉ giữ lại các cột có trong df
        agg_cols = {k: v for k, v in resample_dict.items() if k in data.columns}
        df_4h = data.resample("4h").agg(agg_cols).dropna()

        # 2. Tính Macro Trend Filter: Daily EMA 200 (Shift 1 ngày để chống Look-Ahead Bias)
        daily_close = data["close"].resample("1D").last().dropna()
        daily_ema = daily_close.ewm(span=self.config.macro_ema_period, adjust=False).mean()
        daily_ema_shifted = daily_ema.shift(1)
        df_4h["macro_daily_ema"] = daily_ema_shifted.reindex(df_4h.index, method="ffill")

        # 3. Tính ATR(14) trên khung 4H
        high_low = df_4h["high"] - df_4h["low"]
        high_close = (df_4h["high"] - df_4h["close"].shift(1)).abs()
        low_close = (df_4h["low"] - df_4h["close"].shift(1)).abs()
        tr = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
        df_4h["atr"] = tr.rolling(window=self.config.atr_period).mean()

        # 4. Tính ADX(14)
        up_move = df_4h["high"] - df_4h["high"].shift(1)
        down_move = df_4h["low"].shift(1) - df_4h["low"]
        plus_dm = np.where((up_move > down_move) & (up_move > 0), up_move, 0.0)
        minus_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0.0)

        alpha = 1.0 / self.config.adx_period
        smooth_tr = tr.ewm(alpha=alpha, adjust=False).mean()
        smooth_plus = pd.Series(plus_dm, index=df_4h.index).ewm(alpha=alpha, adjust=False).mean()
        smooth_minus = pd.Series(minus_dm, index=df_4h.index).ewm(alpha=alpha, adjust=False).mean()

        plus_di = 100.0 * (smooth_plus / (smooth_tr + 1e-9))
        minus_di = 100.0 * (smooth_minus / (smooth_tr + 1e-9))
        dx = 100.0 * ((plus_di - minus_di).abs() / ((plus_di + minus_di).abs() + 1e-9))
        df_4h["adx"] = dx.ewm(alpha=alpha, adjust=False).mean()

        # 5. Donchian Channels (Shift 1 để breakout qua đỉnh/đáy các nến ĐÃ ĐÓNG)
        df_4h["donchian_high"] = df_4h["high"].shift(1).rolling(window=self.config.donchian_entry_period).max()
        df_4h["donchian_low"] = df_4h["low"].shift(1).rolling(window=self.config.donchian_entry_period).min()
        df_4h["donchian_exit_high"] = df_4h["high"].shift(1).rolling(window=self.config.donchian_exit_period).max()
        df_4h["donchian_exit_low"] = df_4h["low"].shift(1).rolling(window=self.config.donchian_exit_period).min()

        # 6. Logic sinh tín hiệu
        signals = pd.DataFrame(index=df_4h.index)
        signals["signal"] = "HOLD"
        signals["exit_long"] = False
        signals["exit_short"] = False
        signals["session_close"] = False
        signals["atr"] = df_4h["atr"]
        signals["sl_multiplier"] = self.config.sl_multiplier
        signals["tp_multiplier"] = self.config.tp_multiplier

        close = df_4h["close"]
        adx_trending = df_4h["adx"] >= self.config.adx_threshold
        macro_bull = df_4h["macro_daily_ema"].isna() | (close > df_4h["macro_daily_ema"])
        macro_bear = df_4h["macro_daily_ema"].isna() | (close < df_4h["macro_daily_ema"])

        # Long: Phá đỉnh Donchian 20 + ADX >= 20 + Giá > Daily EMA 200
        long_cond = (close > df_4h["donchian_high"]) & adx_trending & macro_bull
        # Short: Thủng đáy Donchian 20 + ADX >= 20 + Giá < Daily EMA 200
        short_cond = (close < df_4h["donchian_low"]) & adx_trending & macro_bear

        signals.loc[long_cond, "signal"] = "BUY"
        signals.loc[short_cond, "signal"] = "SELL"

        # Thoát lệnh
        signals.loc[close < df_4h["donchian_exit_low"], "exit_long"] = True
        signals.loc[close > df_4h["donchian_exit_high"], "exit_short"] = True

        return df_4h, signals

    def _generate_option_b_session(self, df_1h: pd.DataFrame) -> Tuple[pd.DataFrame, pd.DataFrame]:
        """
        Option B: 1H Asian Session Breakout.
        - Khung giờ Á (00:00 - 06:59 UTC): Xác định Asian High & Low.
        - Khung giờ Âu/Mỹ (07:00 - 17:00 UTC): Đánh breakout theo chiều Macro Daily EMA.
        - Khung giờ 21:00 UTC: Đóng bắt buộc toàn bộ vị thế trước 22:00 Rollover (0 Swap!).
        """
        data = df_1h.copy()
        if not isinstance(data.index, pd.DatetimeIndex):
            data["timestamp"] = pd.to_datetime(data["timestamp"], utc=True)
            data = data.set_index("timestamp")
        data = data.sort_index()

        # 1. Tính Macro Daily EMA 200 (Shift 1)
        daily_close = data["close"].resample("1D").last().dropna()
        daily_ema = daily_close.ewm(span=self.config.macro_ema_period, adjust=False).mean()
        daily_ema_shifted = daily_ema.shift(1)
        data["macro_daily_ema"] = daily_ema_shifted.reindex(data.index, method="ffill")

        # 2. Tính ATR(14)
        high_low = data["high"] - data["low"]
        high_close = (data["high"] - data["close"].shift(1)).abs()
        low_close = (data["low"] - data["close"].shift(1)).abs()
        tr = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
        data["atr"] = tr.rolling(window=self.config.atr_period).mean()

        # 3. Tính Asian Range cho từng ngày
        data["date"] = data.index.date
        data["hour"] = data.index.hour

        # Lọc các nến thuộc phiên Á: 0 <= hour < 7
        asian_candles = data[(data["hour"] >= self.config.asian_start_hour_utc) & (data["hour"] < self.config.asian_end_hour_utc)]
        asian_high_by_date = asian_candles.groupby("date")["high"].max()
        asian_low_by_date = asian_candles.groupby("date")["low"].min()

        data["asian_high"] = data["date"].map(asian_high_by_date)
        data["asian_low"] = data["date"].map(asian_low_by_date)

        # 4. Sinh tín hiệu
        signals = pd.DataFrame(index=data.index)
        signals["signal"] = "HOLD"
        signals["exit_long"] = False
        signals["exit_short"] = False
        signals["session_close"] = False
        signals["atr"] = data["atr"]
        signals["sl_multiplier"] = self.config.session_sl_atr_mult
        signals["tp_multiplier"] = self.config.session_tp_atr_mult

        # Đóng phiên tại 21:00 UTC mỗi ngày để tránh Swap 22:00
        signals.loc[data["hour"] == self.config.session_close_hour_utc, "session_close"] = True

        # Đánh breakout trong khung trade_start_hour đến trade_end_hour
        trade_window = (data["hour"] >= self.config.trade_start_hour_utc) & (data["hour"] <= self.config.trade_end_hour_utc)
        
        close = data["close"]
        macro_bull = data["macro_daily_ema"].isna() | (close > data["macro_daily_ema"])
        macro_bear = data["macro_daily_ema"].isna() | (close < data["macro_daily_ema"])

        long_cond = trade_window & (close > data["asian_high"]) & macro_bull & (data["asian_high"].notna())
        short_cond = trade_window & (close < data["asian_low"]) & macro_bear & (data["asian_low"].notna())

        # Giới hạn tối đa 1 tín hiệu vào lệnh mỗi ngày để tránh whipsaw
        # Ta duyệt qua các ngày và chỉ kích hoạt tín hiệu đầu tiên xuất hiện
        traded_dates = set()
        for ts, is_long, is_short in zip(data.index, long_cond, short_cond):
            d = ts.date()
            if d in traded_dates:
                continue
            if is_long:
                signals.loc[ts, "signal"] = "BUY"
                traded_dates.add(d)
            elif is_short:
                signals.loc[ts, "signal"] = "SELL"
                traded_dates.add(d)

        return data, signals
