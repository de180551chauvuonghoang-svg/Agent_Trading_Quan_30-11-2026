"""
Module kết nối MetaTrader 5 để lấy dữ liệu nến/tick và đặt lệnh XAU/USD.
"""
from src.utils.logger import logger

class MT5GoldConnector:
    def __init__(self, account: int = 0, password: str = "", server: str = "", terminal_path: str = ""):
        self.account = account
        self.password = password
        self.server = server
        self.terminal_path = terminal_path
        self.connected = False

    def initialize(self) -> bool:
        try:
            import MetaTrader5 as mt5
            init_kwargs = {}
            if self.terminal_path:
                init_kwargs["path"] = self.terminal_path
            
            if not mt5.initialize(**init_kwargs):
                logger.error(f"Khởi tạo MT5 thất bại, error code: {mt5.last_error()}")
                return False

            if self.account and self.password and self.server:
                authorized = mt5.login(self.account, password=self.password, server=self.server)
                if not authorized:
                    logger.error(f"Đăng nhập MT5 thất bại cho account {self.account}, error code: {mt5.last_error()}")
                    return False
            
            logger.info("Kết nối MetaTrader 5 thành công.")
            self.connected = True
            return True
        except ImportError:
            logger.warning("Thư viện MetaTrader5 chưa được cài đặt hoặc đang chạy trên OS không phải Windows.")
            return False
        except Exception as e:
            logger.error(f"Lỗi kết nối MT5: {e}")
            return False

    def shutdown(self):
        try:
            import MetaTrader5 as mt5
            mt5.shutdown()
            self.connected = False
            logger.info("Đã ngắt kết nối MT5.")
        except Exception:
            pass
