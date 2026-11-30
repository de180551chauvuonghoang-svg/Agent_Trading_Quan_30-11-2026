import asyncio
import sys
import os
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, os.path.abspath("."))
from src.core.logging import logger
from src.data_ingestion.historical_data import BinanceHistoricalDownloader

ALTCOIN_SYMBOLS = ["AVAXUSDT", "LINKUSDT", "DOGEUSDT", "ADAUSDT", "DOTUSDT", "LTCUSDT"]
START_DATE = datetime(2022, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
END_DATE = datetime(2026, 11, 30, 0, 0, 0, tzinfo=timezone.utc)

async def download_altcoins():
    downloader = BinanceHistoricalDownloader(is_futures=True, output_dir="data/historical")
    
    for symbol in ALTCOIN_SYMBOLS:
        target_file = Path(f"data/historical/{symbol.lower()}_1h_2022_2026.csv")
        if target_file.exists() and target_file.stat().st_size > 1_000_000:
            logger.info(f"File {target_file} đã tồn tại sẵn ({target_file.stat().st_size:,} bytes). Bỏ qua.")
            continue
            
        logger.info(f"Bắt đầu tải {symbol} từ {START_DATE.date()} đến {END_DATE.date()}...")
        try:
            df = await downloader.download_range(
                symbol=symbol,
                interval="1h",
                start_date=START_DATE,
                end_date=END_DATE
            )
            df.to_csv(target_file, index=False)
            logger.info(f"ĐÃ LƯU {symbol}: {len(df):,} nến 1H vào {target_file}")
        except Exception as e:
            logger.error(f"Lỗi tải {symbol}: {e}")
        await asyncio.sleep(1.0)

if __name__ == "__main__":
    asyncio.run(download_altcoins())
