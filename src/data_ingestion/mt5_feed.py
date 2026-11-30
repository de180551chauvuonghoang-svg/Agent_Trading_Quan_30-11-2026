import asyncio
from datetime import datetime, timezone
from typing import Optional, Callable, Dict, Any, Awaitable
import pandas as pd
import numpy as np
import MetaTrader5 as mt5

from src.config.settings import settings
from src.core.logging import logger

GoldBarCallback = Callable[[Dict[str, Any], pd.DataFrame], Awaitable[None]]

class MT5LiveFeed:
    """
    Module thu thập dữ liệu trực tiếp XAU/USD từ MetaTrader 5 Terminal:
    - Kết nối MetaTrader 5 tự động bằng thông tin cấu hình từ settings.
    - Cold Start: Tải sẵn 250 nến 1D (tính Daily EMA 200) và 120 nến 4H.
    - Giữ bộ đệm In-Memory DataFrames (1D & 4H).
    - Polling nhẹ nhàng (chu kỳ 5s): Phát hiện thời điểm nến 4H đóng hoàn toàn
      thông qua sự thay đổi timestamp của nến đang hình thành, kích hoạt callback on_bar_close.
    - 100% Không Repaint: Chỉ xử lý tín hiệu khi nến đã đóng hoàn toàn.
    """

    def __init__(
        self,
        symbol: str = "XAUUSD",
        timeframe_name: str = "4h",
        poll_interval_sec: float = 5.0,
        on_bar_close: Optional[GoldBarCallback] = None,
    ):
        self.symbol = symbol.upper()
        self.timeframe_name = timeframe_name
        self.poll_interval_sec = poll_interval_sec
        self.on_bar_close = on_bar_close

        self.buffer_1d = pd.DataFrame()
        self.buffer_4h = pd.DataFrame()
        self.latest_price: Optional[float] = None

        self._connected = False
        self._running = False
        self._last_open_bar_time: Optional[int] = None
        self._poll_task: Optional[asyncio.Task] = None

    def connect(self) -> bool:
        """Kết nối tới MT5 Terminal."""
        init_kwargs = {}
        if settings.mt5_path:
            init_kwargs["path"] = settings.mt5_path
        if settings.mt5_account:
            init_kwargs["login"] = int(settings.mt5_account)
        if settings.mt5_password:
            init_kwargs["password"] = settings.mt5_password
        if settings.mt5_server:
            init_kwargs["server"] = settings.mt5_server

        if not mt5.initialize(**init_kwargs):
            err = mt5.last_error()
            logger.error(f"Khởi tạo MT5 thất bại: {err}")
            return False

        account_info = mt5.account_info()
        if account_info is None:
            err = mt5.last_error()
            logger.error(f"Đăng nhập tài khoản MT5 thất bại: {err}")
            mt5.shutdown()
            return False

        # Chọn symbol
        mt5.symbol_select(self.symbol, True)
        logger.info(
            f"Kết nối MT5 Live Feed thành công! Account: {account_info.login}, "
            f"Server: {account_info.server}, Symbol: {self.symbol}"
        )
        self._connected = True
        return True

    def _parse_rates(self, rates: np.ndarray) -> pd.DataFrame:
        """Chuyển đổi numpy record array từ MT5 thành DataFrame chuẩn hóa."""
        if rates is None or len(rates) == 0:
            return pd.DataFrame()

        df = pd.DataFrame(rates)
        df["timestamp"] = pd.to_datetime(df["time"], unit="s", utc=True)
        df = df.set_index("timestamp").sort_index()

        s_info = mt5.symbol_info(self.symbol)
        point = s_info.point if s_info else 0.01

        df = df.rename(columns={"tick_volume": "volume"})
        df["spread_points"] = df["spread"].astype(int)
        df["spread_usd"] = df["spread_points"] * point

        cols = ["open", "high", "low", "close", "volume", "spread_points", "spread_usd"]
        return df[[c for c in cols if c in df.columns]]

    async def warm_up(self):
        """Tải trước dữ liệu nến 1D và 4H cho Vàng (Cold Start)."""
        logger.info(f"Bắt đầu Cold Start Warm-up MT5 cho {self.symbol}...")

        # 1. Tải 250 nến 1D (để tính Daily EMA 200)
        rates_1d = mt5.copy_rates_from_pos(self.symbol, mt5.TIMEFRAME_D1, 0, 250)
        self.buffer_1d = self._parse_rates(rates_1d)

        # 2. Tải 120 nến 4H
        rates_4h = mt5.copy_rates_from_pos(self.symbol, mt5.TIMEFRAME_H4, 0, 120)
        self.buffer_4h = self._parse_rates(rates_4h)

        if not self.buffer_4h.empty:
            # Ghi nhận timestamp của nến đang mở mới nhất
            raw_last = rates_4h[-1]
            self._last_open_bar_time = int(raw_last["time"])
            self.latest_price = float(raw_last["close"])

        logger.info(
            f"Warm-up {self.symbol} hoàn tất: {len(self.buffer_1d)} nến 1D, "
            f"{len(self.buffer_4h)} nến 4H. Nến 4H mở gần nhất lúc: "
            f"{datetime.fromtimestamp(self._last_open_bar_time, tz=timezone.utc) if self._last_open_bar_time else 'N/A'}"
        )

    def get_combined_dataframe(self) -> pd.DataFrame:
        """
        Ghép nến 4H với Macro Daily EMA 200 (Shift 1 ngày chống look-ahead)
        sẵn sàng nạp vào mô hình GoldStrategy Option A.
        """
        df_4h = self.buffer_4h.copy()
        df_1d = self.buffer_1d.copy()

        if df_4h.empty or df_1d.empty:
            return df_4h

        # Tính Daily EMA 200 và shift 1 ngày
        daily_ema = df_1d["close"].ewm(span=200, adjust=False).mean()
        daily_ema_shifted = daily_ema.shift(1)

        df_4h["macro_daily_ema"] = daily_ema_shifted.reindex(df_4h.index, method="ffill")
        return df_4h

    async def start(self):
        """Khởi động vòng lặp polling phát hiện nến 4H đóng."""
        self._running = True
        logger.info(f"Bắt đầu lắng nghe nến 4H {self.symbol} qua polling mỗi {self.poll_interval_sec}s...")

        while self._running:
            try:
                await asyncio.sleep(self.poll_interval_sec)
                if not self._connected:
                    if not self.connect():
                        continue

                # Lấy 2 nến 4H gần nhất: [closed_bar, current_open_bar]
                rates = mt5.copy_rates_from_pos(self.symbol, mt5.TIMEFRAME_H4, 0, 2)
                if rates is None or len(rates) < 2:
                    continue

                self.latest_price = float(rates[-1]["close"])
                curr_open_time = int(rates[-1]["time"])

                # Nếu thời điểm mở nến mới thay đổi -> Nến phía trước ĐÃ ĐÓNG HOÀN TOÀN!
                if self._last_open_bar_time is not None and curr_open_time != self._last_open_bar_time:
                    closed_raw = rates[-2]
                    closed_ts = datetime.fromtimestamp(closed_raw["time"], tz=timezone.utc)

                    logger.info(
                        f"🔔 [GOLD 4H CLOSED] {self.symbol} tại {closed_ts} | "
                        f"Close: {closed_raw['close']} | High: {closed_raw['high']} | Low: {closed_raw['low']}"
                    )

                    # Cập nhật buffer 4H
                    closed_df = self._parse_rates(np.array([closed_raw]))
                    self.buffer_4h = pd.concat([self.buffer_4h, closed_df])
                    self.buffer_4h = self.buffer_4h[~self.buffer_4h.index.duplicated(keep="last")].sort_index()
                    if len(self.buffer_4h) > 150:
                        self.buffer_4h = self.buffer_4h.iloc[-150:]

                    # Cập nhật buffer 1D định kỳ nếu cần
                    rates_1d = mt5.copy_rates_from_pos(self.symbol, mt5.TIMEFRAME_D1, 0, 250)
                    if rates_1d is not None and len(rates_1d) > 0:
                        self.buffer_1d = self._parse_rates(rates_1d)

                    self._last_open_bar_time = curr_open_time

                    # Gọi callback xử lý tín hiệu
                    if self.on_bar_close is not None:
                        candle_dict = {
                            "timestamp": closed_ts,
                            "open": float(closed_raw["open"]),
                            "high": float(closed_raw["high"]),
                            "low": float(closed_raw["low"]),
                            "close": float(closed_raw["close"]),
                            "volume": float(closed_raw["tick_volume"]),
                            "spread_points": int(closed_raw["spread"]),
                        }
                        combined_df = self.get_combined_dataframe()
                        await self.on_bar_close(candle_dict, combined_df)
                else:
                    self._last_open_bar_time = curr_open_time

            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Lỗi trong vòng lặp polling MT5 Live Feed: {e}")

    def stop(self):
        """Dừng polling và đóng kết nối."""
        self._running = False
        if self._connected:
            mt5.shutdown()
            self._connected = False
            logger.info("Đã đóng kết nối MT5 Live Feed.")
