"""
Điểm khởi chạy chính của hệ thống Multi-Agent Quant Trading.
"""
from src.core.logging import logger
from src.config.settings import settings
from src.connectors.crypto_connector import CryptoConnector
from src.connectors.gold_connector import MT5GoldConnector
from src.data_ingestion.news_filter import HardNewsFilter

def main():
    logger.info("=== KHỞI ĐỘNG HỆ THỐNG QUANT TRADING AGENT (CRYPTO & XAU/USD) v2.0 ===")
    logger.info(f"Môi trường: {settings.environment} | Log Level: {settings.log_level}")
    logger.info(f"Cấu hình: Sàn Crypto={settings.crypto_exchange}, Testnet={settings.crypto_testnet}")
    logger.info(f"Cấu hình Rủi ro: Tối đa/lệnh={settings.max_account_risk_per_trade * 100}%, Tối đa DD/ngày={settings.daily_max_drawdown * 100}%")

    # 1. Khởi tạo Hard News Filter
    news_filter = HardNewsFilter()
    logger.info(f"Hard News Filter đã nạp endpoint: {news_filter.calendar_url}")

    # 2. Khởi tạo kết nối Crypto
    crypto = CryptoConnector(
        exchange_id=settings.crypto_exchange,
        api_key=settings.crypto_api_key,
        api_secret=settings.crypto_api_secret,
        testnet=settings.crypto_testnet
    )
    crypto.initialize()

    # 3. Khởi tạo kết nối MT5 (Vàng)
    gold = MT5GoldConnector(
        account=0,
        password="",
        server="",
        terminal_path=""
    )
    gold.initialize()

    logger.info("Hạ tầng Sprint 1 sẵn sàng cho Phase 1: Ingestion & Chiến lược Crypto.")

if __name__ == "__main__":
    main()
