"""
Điểm khởi chạy chính của hệ thống Multi-Agent Quant Trading.
"""
from src.utils.logger import logger
from config.settings import settings
from src.connectors.crypto_connector import CryptoConnector
from src.connectors.gold_connector import MT5GoldConnector

def main():
    logger.info("=== KHỞI ĐỘNG HỆ THỐNG QUANT TRADING AGENT (CRYPTO & XAU/USD) ===")
    logger.info(f"Cấu hình: Sàn Crypto={settings.crypto_exchange}, Testnet={settings.crypto_testnet}")
    logger.info(f"Cấu hình Rủi ro: Tối đa/lệnh={settings.max_risk_per_trade * 100}%, Tối đa DD/ngày={settings.daily_max_drawdown * 100}%")

    # 1. Khởi tạo kết nối Crypto
    crypto = CryptoConnector(
        exchange_id=settings.crypto_exchange,
        api_key=settings.crypto_api_key,
        api_secret=settings.crypto_api_secret,
        testnet=settings.crypto_testnet
    )
    crypto.initialize()

    # 2. Khởi tạo kết nối MT5 (Vàng)
    gold = MT5GoldConnector(
        account=settings.mt5_account,
        password=settings.mt5_password,
        server=settings.mt5_server,
        terminal_path=settings.mt5_path
    )
    gold.initialize()

    logger.info("Hệ thống đã sẵn sàng cho giai đoạn phát triển chiến lược và backtest.")

if __name__ == "__main__":
    main()
