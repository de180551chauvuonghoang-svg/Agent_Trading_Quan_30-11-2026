import asyncio
import json
from datetime import datetime, timezone
from typing import Dict, List, Optional, Callable, Any, Awaitable
import httpx
import pandas as pd
import websockets
from src.config.settings import settings
from src.core.logging import logger

BarCallback = Callable[[str, Dict[str, Any], pd.DataFrame], Awaitable[None]]

class BinanceFuturesLiveIngestion:
    """
    Module thu thập dữ liệu nến trực tiếp qua Binance Futures WebSocket:
    - Hỗ trợ kết nối Stream tổng hợp (Combined Streams) cho toàn bộ danh mục 5 đồng coin.
    - Cơ chế Cold Start Warm-up: Tự động tải 250 nến 1D (tính Daily EMA 200) và 100 nến 4H trước khi stream.
    - Tự động duy trì nến trong bộ đệm In-Memory DataFrame để tính toán chỉ báo ngay lập tức.
    - Tự động kết nối lại (Auto-Reconnect) với Exponential Backoff khi mất mạng.
    - Chỉ kích hoạt callback on_bar_close khi nhận được flag nến đóng (k.x == True).
    """
    def __init__(
        self,
        symbols: Optional[List[str]] = None,
        timeframe: str = "4h",
        is_testnet: bool = True,
        on_bar_close: Optional[BarCallback] = None
    ):
        self.symbols = [s.upper() for s in (symbols or settings.portfolio_symbols)]
        self.timeframe = timeframe
        self.is_testnet = is_testnet
        self.on_bar_close = on_bar_close

        self.rest_base_url = (
            settings.binance_fapi_testnet_url if is_testnet else settings.binance_fapi_live_url
        )
        self.ws_base_url = (
            settings.binance_ws_testnet_url if is_testnet else settings.binance_ws_live_url
        )

        # Bộ đệm dữ liệu nến cho từng symbol
        self.buffer_4h: Dict[str, pd.DataFrame] = {}
        self.buffer_1d: Dict[str, pd.DataFrame] = {}
        self.latest_prices: Dict[str, float] = {}

        self._running = False
        self._ws_task: Optional[asyncio.Task] = None

    def get_combined_stream_url(self) -> str:
        """Tạo URL combined stream: wss://stream.binancefuture.com/stream?streams=btcusdt@kline_4h/..."""
        streams = [f"{s.lower()}@kline_{self.timeframe}" for s in self.symbols]
        stream_path = "/".join(streams)
        return f"{self.ws_base_url}/stream?streams={stream_path}"

    async def warm_up_symbol(self, client: httpx.AsyncClient, symbol: str):
        """Tải nến quá khứ qua REST API để khởi tạo chỉ báo."""
        logger.info(f"Đang warm-up dữ liệu nến cho {symbol}...")
        
        # 1. Tải 250 nến 1D (để tính Daily EMA 200)
        resp_1d = await client.get(
            f"{self.rest_base_url}/fapi/v1/klines",
            params={"symbol": symbol, "interval": "1d", "limit": 250},
            timeout=15.0
        )
        resp_1d.raise_for_status()
        raw_1d = resp_1d.json()

        df_1d = self._parse_klines(raw_1d)
        self.buffer_1d[symbol] = df_1d

        # 2. Tải 120 nến 4H (để tính Donchian 20/10 và ATR 14)
        resp_4h = await client.get(
            f"{self.rest_base_url}/fapi/v1/klines",
            params={"symbol": symbol, "interval": self.timeframe, "limit": 120},
            timeout=15.0
        )
        resp_4h.raise_for_status()
        raw_4h = resp_4h.json()

        df_4h = self._parse_klines(raw_4h)
        self.buffer_4h[symbol] = df_4h
        if not df_4h.empty:
            self.latest_prices[symbol] = float(df_4h["close"].iloc[-1])

        logger.info(
            f"Warm-up {symbol} hoàn tất: {len(df_1d)} nến 1D ({df_1d.index[0].strftime('%Y-%m-%d')} đến {df_1d.index[-1].strftime('%Y-%m-%d')}), "
            f"{len(df_4h)} nến {self.timeframe}."
        )

    async def warm_up_all(self):
        """Warm-up toàn bộ 5 đồng coin song song."""
        logger.info(f"Bắt đầu Cold Start Warm-up cho danh mục: {', '.join(self.symbols)}...")
        async with httpx.AsyncClient() as client:
            tasks = [self.warm_up_symbol(client, s) for s in self.symbols]
            await asyncio.gather(*tasks)
        logger.info("Cold Start Warm-up toàn danh mục thành công!")

    def _parse_klines(self, raw_data: List[List[Any]]) -> pd.DataFrame:
        """Chuyển đổi dữ liệu nến thô từ Binance thành DataFrame chuẩn hóa."""
        records = []
        for k in raw_data:
            open_time = datetime.fromtimestamp(k[0] / 1000.0, tz=timezone.utc)
            records.append({
                "timestamp": open_time,
                "open": float(k[1]),
                "high": float(k[2]),
                "low": float(k[3]),
                "close": float(k[4]),
                "volume": float(k[5]),
                "quote_volume": float(k[7]),
                "trades_count": int(k[8])
            })
        df = pd.DataFrame(records).set_index("timestamp").sort_index()
        return df

    def get_combined_dataframe(self, symbol: str) -> pd.DataFrame:
        """
        Ghép nến 4H và nến 1D (đã shift 1 bar để chống look-ahead) 
        sẵn sàng để đưa thẳng vào RegimeTrendStrategy.
        """
        df_4h = self.buffer_4h.get(symbol, pd.DataFrame()).copy()
        df_1d = self.buffer_1d.get(symbol, pd.DataFrame()).copy()

        if df_4h.empty or df_1d.empty:
            return df_4h

        # Tính Daily EMA 200 và shift 1 ngày
        daily_ema = df_1d["close"].ewm(span=200, adjust=False).mean()
        daily_ema_shifted = daily_ema.shift(1)

        # Reindex sang khung 4H
        df_4h["macro_daily_ema"] = daily_ema_shifted.reindex(df_4h.index, method="ffill")
        return df_4h

    async def start(self):
        """Khởi động luồng lắng nghe WebSocket kèm cơ chế Reconnect tự động."""
        self._running = True
        ws_url = self.get_combined_stream_url()
        backoff_sec = 1.0

        logger.info(f"Đang kết nối Binance Futures WebSocket: {ws_url}")

        while self._running:
            try:
                async with websockets.connect(
                    ws_url,
                    ping_interval=20,
                    ping_timeout=20,
                    close_timeout=10
                ) as ws:
                    logger.info("WebSocket Binance Futures kết nối thành công. Đang lắng nghe nến...")
                    backoff_sec = 1.0  # Reset backoff khi kết nối ổn định

                    while self._running:
                        try:
                            msg = await asyncio.wait_for(ws.recv(), timeout=30.0)
                            await self._handle_message(msg)
                        except asyncio.TimeoutError:
                            # Ping kiểm tra heartbeat
                            pong_waiter = await ws.ping()
                            await asyncio.wait_for(pong_waiter, timeout=10.0)
            except asyncio.CancelledError:
                logger.info("Luồng WebSocket nhận tín hiệu dừng (Cancelled).")
                break
            except Exception as e:
                if not self._running:
                    break
                logger.warning(
                    f"Mất kết nối WebSocket ({e}). Thử kết nối lại sau {backoff_sec:.1f}s..."
                )
                await asyncio.sleep(backoff_sec)
                backoff_sec = min(backoff_sec * 2.0, 60.0)

    async def _handle_message(self, raw_msg: str):
        """Xử lý gói tin kline từ Binance."""
        try:
            data = json.loads(raw_msg)
            # Dạng combined stream: {"stream": "...", "data": {"e": "kline", ...}}
            payload = data.get("data", data)
            if payload.get("e") != "kline":
                return

            k = payload.get("k", {})
            symbol = payload.get("s", k.get("s", "")).upper()
            is_closed = k.get("x", False)

            candle = {
                "timestamp": datetime.fromtimestamp(k.get("t", 0) / 1000.0, tz=timezone.utc),
                "close_time": int(k.get("T", k.get("t", 0))),
                "open": float(k.get("o", 0.0)),
                "high": float(k.get("h", 0.0)),
                "low": float(k.get("l", 0.0)),
                "close": float(k.get("c", 0.0)),
                "volume": float(k.get("v", 0.0)),
                "is_closed": is_closed
            }

            # Cập nhật giá live liên tục cho Signal Radar
            if symbol and candle["close"] > 0:
                self.latest_prices[symbol] = candle["close"]

            # Chỉ kích hoạt logic giao dịch khi NẾN ĐÓNG HOÀN TOÀN
            if is_closed:
                logger.info(
                    f"🔔 [BAR CLOSED] {symbol} {self.timeframe} tại {candle['timestamp']} | "
                    f"Close: {candle['close']} | High: {candle['high']} | Low: {candle['low']}"
                )
                # Cập nhật vào buffer 4H
                if symbol in self.buffer_4h:
                    ts = candle["timestamp"]
                    new_row = pd.DataFrame([{
                        "open": candle["open"],
                        "high": candle["high"],
                        "low": candle["low"],
                        "close": candle["close"],
                        "volume": candle["volume"],
                        "quote_volume": 0.0,
                        "trades_count": 0
                    }], index=[ts])

                    # Nối vào buffer và giữ tối đa 150 nến gần nhất
                    updated_df = pd.concat([self.buffer_4h[symbol], new_row])
                    updated_df = updated_df[~updated_df.index.duplicated(keep="last")].sort_index()
                    if len(updated_df) > 150:
                        updated_df = updated_df.iloc[-150:]
                    self.buffer_4h[symbol] = updated_df

                # Gọi callback nếu có đăng ký
                if self.on_bar_close is not None:
                    full_df = self.get_combined_dataframe(symbol)
                    await self.on_bar_close(symbol, candle, full_df)

        except Exception as e:
            logger.error(f"Lỗi phân tích gói tin WebSocket: {e}")

    async def stop(self):
        """Dừng kết nối an toàn."""
        logger.info("Đang dừng dịch vụ Binance Futures Live Ingestion...")
        self._running = False
        if self._ws_task and not self._ws_task.done():
            self._ws_task.cancel()
            try:
                await self._ws_task
            except asyncio.CancelledError:
                pass
        logger.info("Dịch vụ Ingestion đã dừng sạch sẽ.")
