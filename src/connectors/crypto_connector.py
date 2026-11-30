"""
Module kết nối sàn Crypto (Binance/Bybit/OKX) qua CCXT.
"""
from src.utils.logger import logger

class CryptoConnector:
    def __init__(self, exchange_id: str = "binance", api_key: str = "", api_secret: str = "", testnet: bool = True):
        self.exchange_id = exchange_id
        self.api_key = api_key
        self.api_secret = api_secret
        self.testnet = testnet
        self.client = None

    def initialize(self) -> bool:
        try:
            import ccxt
            exchange_class = getattr(ccxt, self.exchange_id)
            self.client = exchange_class({
                'apiKey': self.api_key,
                'secret': self.api_secret,
                'enableRateLimit': True,
            })
            if self.testnet and hasattr(self.client, 'set_sandbox_mode'):
                self.client.set_sandbox_mode(True)
            
            logger.info(f"Kết nối sàn Crypto {self.exchange_id} (Testnet={self.testnet}) thành công.")
            return True
        except Exception as e:
            logger.error(f"Lỗi khởi tạo kết nối Crypto: {e}")
            return False
