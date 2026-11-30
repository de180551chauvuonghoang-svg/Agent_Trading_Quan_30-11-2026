import asyncio
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Optional, List, Dict, Any
import httpx
import pandas as pd
import numpy as np
from src.core.logging import logger

BINANCE_SPOT_KLINES_URL = "https://api.binance.com/api/v3/klines"
BINANCE_FUTURES_KLINES_URL = "https://fapi.binance.com/fapi/v1/klines"

class BinanceHistoricalDownloader:
    """
    Module thu thập dữ liệu nến lịch sử thực tế từ Binance API (Spot & Futures).
    Hỗ trợ phân trang tự động, xử lý giới hạn tốc độ và lưu định dạng Parquet/CSV.
    """
    def __init__(self, is_futures: bool = False, output_dir: str = "data/historical"):
        self.base_url = BINANCE_FUTURES_KLINES_URL if is_futures else BINANCE_SPOT_KLINES_URL
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)

    async def fetch_klines_chunk(
        self,
        client: httpx.AsyncClient,
        symbol: str,
        interval: str,
        start_time_ms: Optional[int] = None,
        end_time_ms: Optional[int] = None,
        limit: int = 1000
    ) -> List[List[Any]]:
        params: Dict[str, Any] = {
            "symbol": symbol.upper(),
            "interval": interval,
            "limit": limit
        }
        if start_time_ms is not None:
            params["startTime"] = start_time_ms
        if end_time_ms is not None:
            params["endTime"] = end_time_ms

        for retry in range(3):
            try:
                resp = await client.get(self.base_url, params=params, timeout=15.0)
                if resp.status_code == 200:
                    return resp.json()
                elif resp.status_code == 429:
                    logger.warning("Binance rate limit (429), ngủ 2 giây...")
                    await asyncio.sleep(2.0)
                else:
                    logger.warning(f"Lỗi fetch {resp.status_code}: {resp.text}")
                    await asyncio.sleep(1.0)
            except Exception as e:
                logger.error(f"Lỗi mạng khi fetch klines ({retry+1}/3): {e}")
                await asyncio.sleep(1.5)
        return []

    async def download_range(
        self,
        symbol: str = "BTCUSDT",
        interval: str = "1h",
        start_date: Optional[datetime] = None,
        end_date: Optional[datetime] = None,
        days_back: int = 365
    ) -> pd.DataFrame:
        """
        Tải toàn bộ nến trong khoảng thời gian xác định và trả về DataFrame chuẩn hóa.
        """
        if end_date is None:
            end_date = datetime.now(timezone.utc)
        if start_date is None:
            start_date = end_date - timedelta(days=days_back)

        start_ms = int(start_date.timestamp() * 1000)
        end_ms = int(end_date.timestamp() * 1000)

        logger.info(
            f"Bắt đầu tải dữ liệu thật cho {symbol} ({interval}) "
            f"từ {start_date.strftime('%Y-%m-%d')} đến {end_date.strftime('%Y-%m-%d')}..."
        )

        all_rows: List[List[Any]] = []
        current_start_ms = start_ms

        async with httpx.AsyncClient(timeout=20.0) as client:
            while current_start_ms < end_ms:
                chunk = await self.fetch_klines_chunk(
                    client=client,
                    symbol=symbol,
                    interval=interval,
                    start_time_ms=current_start_ms,
                    end_time_ms=end_ms,
                    limit=1000
                )
                if not chunk:
                    logger.info("Không còn dữ liệu mới hoặc đã tới mốc kết thúc.")
                    break

                all_rows.extend(chunk)
                last_open_time = chunk[-1][0]
                
                # Điểm bắt đầu tiếp theo là sau nến cuối cùng 1ms
                current_start_ms = last_open_time + 1
                logger.debug(f"Đã nạp {len(all_rows)} nến... Đến mốc: {datetime.fromtimestamp(last_open_time/1000, tz=timezone.utc)}")

                if len(chunk) < 1000:
                    break

                await asyncio.sleep(0.05) # Rate-limit friendly

        if not all_rows:
            logger.warning(f"Không lấy được nến nào cho {symbol} ({interval})")
            return pd.DataFrame()

        # Parse ra DataFrame
        # Binance Kline Format:
        # 0: Open time, 1: Open, 2: High, 3: Low, 4: Close, 5: Volume, 6: Close time, 7: Quote asset volume, 8: Number of trades
        df = pd.DataFrame(all_rows, columns=[
            "open_time", "open", "high", "low", "close", "volume",
            "close_time", "quote_volume", "trades_count",
            "taker_buy_base_asset_volume", "taker_buy_quote_asset_volume", "ignore"
        ])

        # Chuẩn hóa kiểu dữ liệu
        df["timestamp"] = pd.to_datetime(df["open_time"], unit="ms", utc=True)
        numeric_cols = ["open", "high", "low", "close", "volume", "quote_volume"]
        for col in numeric_cols:
            df[col] = df[col].astype(np.float64)
        df["trades_count"] = df["trades_count"].astype(np.int64)

        # Giữ các cột cốt lõi
        df = df[["timestamp", "open", "high", "low", "close", "volume", "quote_volume", "trades_count"]]
        df = df.drop_duplicates(subset=["timestamp"])
        df = df.sort_values(by="timestamp")
        df = df.set_index("timestamp")

        # Lưu file
        file_base = self.output_dir / f"{symbol.lower()}_{interval}"
        csv_path = f"{file_base}.csv"
        df.to_csv(csv_path)
        logger.info(f"Đã lưu thành công {len(df)} nến thật vào file: {csv_path}")

        return df

async def main():
    downloader = BinanceHistoricalDownloader()
    # Tải 365 ngày nến 1h của BTCUSDT
    df = await downloader.download_range(symbol="BTCUSDT", interval="1h", days_back=365)
    print(df.tail())

if __name__ == "__main__":
    asyncio.run(main())
