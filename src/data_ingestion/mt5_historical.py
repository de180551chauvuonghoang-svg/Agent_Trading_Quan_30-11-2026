import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, Tuple
import pandas as pd
import MetaTrader5 as mt5

from src.config.settings import settings
from src.core.logging import logger

DATA_DIR = Path("data/historical")
DATA_DIR.mkdir(parents=True, exist_ok=True)

class MT5HistoricalDownloader:
    """
    Module thu thập dữ liệu lịch sử XAU/USD từ MetaTrader 5 (MetaQuotes-Demo):
    - Tự động phát hiện symbol Vàng: XAUUSD hoặc GOLD.
    - Tải đầy đủ các khung thời gian 1H (và 15m nếu cần) từ 01/01/2022 đến 30/11/2026.
    - Lưu trữ kèm cột spread thực tế (points và USD) của từng nến.
    - Xuất file CSV / Parquet cục bộ để phục vụ Backtest định lượng.
    """

    def __init__(
        self,
        account: Optional[int] = None,
        password: Optional[str] = None,
        server: Optional[str] = None,
        path: Optional[str] = None,
    ):
        self.account = account or settings.mt5_account
        self.password = password or settings.mt5_password
        self.server = server or settings.mt5_server
        self.path = path or settings.mt5_path
        self._connected = False

    def connect(self) -> bool:
        """Khởi tạo kết nối tới MT5 Terminal."""
        init_kwargs = {}
        if self.path:
            init_kwargs["path"] = self.path
        if self.account:
            init_kwargs["login"] = int(self.account)
        if self.password:
            init_kwargs["password"] = self.password
        if self.server:
            init_kwargs["server"] = self.server

        logger.info(f"Đang kết nối tới MT5 Terminal tại: {self.path} (Account: {self.account})...")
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

        logger.info(
            f"Kết nối MT5 thành công! Account: {account_info.login}, "
            f"Server: {account_info.server}, Balance: ${account_info.balance:,.2f}"
        )
        self._connected = True
        return True

    def find_gold_symbol(self) -> str:
        """Tự động phát hiện tên symbol Vàng trên broker."""
        candidates = ["XAUUSD", "GOLD", "XAUUSDm", "XAUUSD.a", "XAUUSD.raw"]
        for sym in candidates:
            info = mt5.symbol_info(sym)
            if info is not None:
                mt5.symbol_select(sym, True)
                logger.info(f"Đã phát hiện symbol Vàng: {sym} (Contract Size: {info.trade_contract_size}, Digits: {info.digits})")
                return sym

        all_symbols = mt5.symbols_get()
        if all_symbols:
            for s in all_symbols:
                if "XAU" in s.name.upper() or "GOLD" in s.name.upper():
                    mt5.symbol_select(s.name, True)
                    logger.info(f"Đã phát hiện symbol Vàng: {s.name}")
                    return s.name

        raise RuntimeError("Không tìm thấy symbol Vàng (XAUUSD/GOLD) trên máy chủ MT5.")

    def find_tech_symbol(self) -> str:
        """Tự động phát hiện tên symbol Chỉ số Công nghệ Mỹ (US100 / USTEC / NAS100)."""
        candidates = ["USTEC", "US100", "NAS100", "NQ", "USTECH100M", "NDX", "USTEC.a"]
        for sym in candidates:
            info = mt5.symbol_info(sym)
            if info is not None:
                mt5.symbol_select(sym, True)
                logger.info(f"Đã phát hiện symbol Tech Index: {sym} (Contract Size: {info.trade_contract_size}, Digits: {info.digits})")
                return sym

        all_symbols = mt5.symbols_get()
        if all_symbols:
            for s in all_symbols:
                name_upper = s.name.upper()
                if "USTEC" in name_upper or "US100" in name_upper or "NAS100" in name_upper:
                    mt5.symbol_select(s.name, True)
                    logger.info(f"Đã phát hiện symbol Tech Index: {s.name}")
                    return s.name

        raise RuntimeError("Không tìm thấy symbol Tech Index (USTEC/US100/NAS100) trên máy chủ MT5.")

    def find_forex_symbol(self, pair: str = "USDJPY") -> str:
        """Tự động phát hiện tên symbol Forex (USDJPY)."""
        candidates = [pair, f"{pair}m", f"{pair}.a", f"{pair}.raw", f"{pair}pro"]
        for sym in candidates:
            info = mt5.symbol_info(sym)
            if info is not None:
                mt5.symbol_select(sym, True)
                logger.info(f"Đã phát hiện symbol Forex: {sym} (Contract Size: {info.trade_contract_size}, Digits: {info.digits})")
                return sym

        all_symbols = mt5.symbols_get()
        if all_symbols:
            for s in all_symbols:
                if pair in s.name.upper():
                    mt5.symbol_select(s.name, True)
                    logger.info(f"Đã phát hiện symbol Forex: {s.name}")
                    return s.name

        raise RuntimeError(f"Không tìm thấy symbol {pair} trên máy chủ MT5.")

    def get_symbol_specs(self, symbol: str) -> dict:
        """Trích xuất toàn bộ thông số kỹ thuật (specs) từ MT5."""
        info = mt5.symbol_info(symbol)
        if info is None:
            raise RuntimeError(f"Không lấy được thông tin symbol {symbol}")
        return {
            "symbol": symbol,
            "contract_size": float(info.trade_contract_size),
            "tick_value": float(info.trade_tick_value),
            "tick_size": float(info.trade_tick_size),
            "volume_min": float(info.volume_min),
            "volume_step": float(info.volume_step),
            "volume_max": float(info.volume_max),
            "point": float(info.point),
            "digits": int(info.digits),
            "swap_long": float(info.swap_long),
            "swap_short": float(info.swap_short),
        }

    def download_data(
        self,
        symbol: str,
        timeframe: int = mt5.TIMEFRAME_H1,
        timeframe_name: str = "1h",
        start_date: datetime = datetime(2022, 1, 1, tzinfo=timezone.utc),
        end_date: datetime = datetime(2026, 11, 30, 23, 59, 59, tzinfo=timezone.utc),
    ) -> pd.DataFrame:
        """Tải dữ liệu lịch sử nến từ start_date đến end_date kèm spread."""
        if not self._connected:
            raise RuntimeError("Chưa kết nối MT5. Hãy gọi .connect() trước.")

        s_info = mt5.symbol_info(symbol)
        point = s_info.point if s_info else 0.01

        logger.info(f"Đang tải dữ liệu {symbol} {timeframe_name} từ {start_date.date()} đến {end_date.date()}...")
        rates = mt5.copy_rates_range(symbol, timeframe, start_date, end_date)
        if rates is None or len(rates) == 0:
            err = mt5.last_error()
            raise RuntimeError(f"Không thể tải rates cho {symbol}: {err}")

        df = pd.DataFrame(rates)
        df["timestamp"] = pd.to_datetime(df["time"], unit="s", utc=True)
        df = df.set_index("timestamp").sort_index()

        # Chuẩn hóa tên cột
        df = df.rename(columns={"tick_volume": "volume"})
        # Đảm bảo spread tính bằng USD ($/oz): point = 0.01 => 25 points = $0.25/oz
        df["spread_points"] = df["spread"].astype(int)
        df["spread_usd"] = df["spread_points"] * point

        # Lọc bỏ các cột thô không cần thiết
        cols_to_keep = ["open", "high", "low", "close", "volume", "spread_points", "spread_usd"]
        df = df[cols_to_keep]

        logger.info(
            f"Tải thành công {len(df):,} nến {timeframe_name} cho {symbol} "
            f"(Từ {df.index[0]} đến {df.index[-1]}). Spread TB: {df['spread_points'].mean():.1f} points (${df['spread_usd'].mean():.3f}/oz)"
        )
        return df

    def save_data(self, df: pd.DataFrame, symbol: str, timeframe_name: str) -> Tuple[Path, Optional[Path]]:
        """Lưu DataFrame ra file CSV và Parquet."""
        clean_sym = symbol.lower().replace(".", "_")
        csv_path = DATA_DIR / f"{clean_sym}_{timeframe_name}_2022_2026.csv"
        df.to_csv(csv_path)
        logger.info(f"Đã lưu CSV: {csv_path} ({csv_path.stat().st_size / (1024*1024):.2f} MB)")

        parquet_path = DATA_DIR / f"{clean_sym}_{timeframe_name}_2022_2026.parquet"
        try:
            df.to_parquet(parquet_path)
            logger.info(f"Đã lưu Parquet: {parquet_path}")
        except Exception as e:
            logger.warning(f"Không thể ghi file Parquet ({e}), bỏ qua.")
            parquet_path = None

        return csv_path, parquet_path

    def shutdown(self):
        """Ngắt kết nối MT5."""
        if self._connected:
            mt5.shutdown()
            self._connected = False
            logger.info("Đã đóng kết nối MT5.")

def main():
    import json
    downloader = MT5HistoricalDownloader()
    if not downloader.connect():
        logger.error("Kết nối thất bại. Dừng chương trình.")
        return

    try:
        gold_symbol = downloader.find_gold_symbol()
        tech_symbol = downloader.find_tech_symbol()
        forex_symbol = downloader.find_forex_symbol("USDJPY")

        specs = {
            "XAUUSD": downloader.get_symbol_specs(gold_symbol),
            "USTEC": downloader.get_symbol_specs(tech_symbol),
            "USDJPY": downloader.get_symbol_specs(forex_symbol),
        }
        specs_file = DATA_DIR / "mt5_symbol_specs.json"
        with open(specs_file, "w", encoding="utf-8") as f:
            json.dump(specs, f, indent=2)
        logger.info(f"Đã lưu symbol specs ra: {specs_file}")

        # 1. Tải Gold (1H và 15m)
        df_gold_1h = downloader.download_data(symbol=gold_symbol, timeframe=mt5.TIMEFRAME_H1, timeframe_name="1h")
        downloader.save_data(df_gold_1h, "xauusd", "1h")

        df_gold_15m = downloader.download_data(symbol=gold_symbol, timeframe=mt5.TIMEFRAME_M15, timeframe_name="15m")
        downloader.save_data(df_gold_15m, "xauusd", "15m")

        # 2. Tải Tech Index (1H) - Lưu cả ustec và us100
        df_tech_1h = downloader.download_data(symbol=tech_symbol, timeframe=mt5.TIMEFRAME_H1, timeframe_name="1h")
        downloader.save_data(df_tech_1h, "ustec", "1h")
        downloader.save_data(df_tech_1h, "us100", "1h")

        # 3. Tải Forex USDJPY (1H)
        df_jpy_1h = downloader.download_data(symbol=forex_symbol, timeframe=mt5.TIMEFRAME_H1, timeframe_name="1h")
        downloader.save_data(df_jpy_1h, "usdjpy", "1h")

    finally:
        downloader.shutdown()

if __name__ == "__main__":
    main()
