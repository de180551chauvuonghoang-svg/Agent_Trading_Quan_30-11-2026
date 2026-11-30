from typing import Optional
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore"
    )

    # Core
    environment: str = Field(default="development", description="development, staging, production")
    log_level: str = Field(default="INFO")

    # TimescaleDB / PostgreSQL
    postgres_host: str = Field(default="localhost")
    postgres_port: int = Field(default=5432)
    postgres_user: str = Field(default="quant")
    postgres_password: str = Field(default="quant_secure_pwd")
    postgres_db: str = Field(default="quant_db")

    @property
    def timescale_dsn(self) -> str:
        return f"postgresql://{self.postgres_user}:{self.postgres_password}@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"

    # Redis In-Memory Bus
    redis_url: str = Field(default="redis://localhost:6379/0")

    # Crypto Exchange (Binance / Bybit)
    crypto_exchange: str = Field(default="binance", description="binance hoặc bybit")
    crypto_api_key: str = Field(default="")
    crypto_api_secret: str = Field(default="")
    crypto_testnet: bool = Field(default=True)
    trading_mode: str = Field(default="testnet", description="testnet hoặc live")

    # Endpoints Binance Futures
    binance_fapi_live_url: str = Field(default="https://fapi.binance.com")
    binance_fapi_testnet_url: str = Field(default="https://testnet.binancefuture.com")
    binance_ws_live_url: str = Field(default="wss://fstream.binance.com")
    binance_ws_testnet_url: str = Field(default="wss://stream.binancefuture.com")

    # Alpha v3.8 Portfolio Configuration (7 Tinh Gọn: Bỏ XRP, DOGE)
    portfolio_symbols: list[str] = Field(
        default=[
            "BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT",
            "ADAUSDT", "LINKUSDT", "LTCUSDT"
        ],
        description="7 cặp tài sản Crypto chất lượng cao trong danh mục Alpha v3.8"
    )
    portfolio_timeframe: str = Field(default="4h", description="Khung thời gian giao dịch chính")

    # Hard News Filter (ForexFactory Public JSON)
    forexfactory_calendar_url: str = Field(
        default="https://nfs.faireconomy.media/ff_calendar_thisweek.json",
        description="Public JSON endpoint của lịch kinh tế ForexFactory"
    )
    news_buffer_before_min: int = Field(default=30, description="Khóa lệnh trước tin đỏ (phút)")
    news_buffer_after_min: int = Field(default=15, description="Mở khóa sau tin đỏ (phút)")
    news_cache_ttl_sec: int = Field(default=3600 * 4, description="TTL cache lịch tin tức trong Redis (giây)")

    # Risk Management & Circuit Breaker (Alpha v3.8 specs)
    max_account_risk_per_trade: float = Field(default=0.009, description="0.90% rủi ro tài khoản / lệnh Crypto")
    daily_max_drawdown: float = Field(default=0.04, description="Ngắt mạch khẩn cấp khi lỗ 4% trong ngày")
    max_concurrent_trades: int = Field(default=4, description="Tối đa 4 vị thế mở đồng thời")
    max_directional_positions: int = Field(default=2, description="Tối đa 2 vị thế cùng chiều (Siết chặt v3.8)")
    max_portfolio_leverage: float = Field(default=3.5, description="Đòn bẩy tối đa danh mục 3.5x")
    state_reconciliation_interval_sec: int = Field(default=30)

    # Alpha v3.6 & v3.7 Scaling & Multi-Stage Pyramiding Parameters
    enable_v36_features: bool = Field(default=True, description="Kích hoạt tính năng Alpha v3.6/v3.7 (Breakeven, Pyramid, Chandelier)")
    pyramid_r_threshold: float = Field(default=1.5, description="Ngưỡng lợi nhuận +1.5R để dời Breakeven & cho phép Pyramiding Tầng 1")
    pyramid_size_mult: float = Field(default=0.5, description="Tỷ lệ quy mô lệnh nhồi Tầng 1 (50% lệnh gốc)")
    gold_max_pyramids: int = Field(default=2, description="Số tầng nhồi tối đa cho Vàng (2 tầng cho Alpha v3.7)")
    gold_pyramid2_r_threshold: float = Field(default=2.5, description="Ngưỡng lợi nhuận +2.5R cho nhồi Tầng 2 Vàng")
    gold_pyramid2_size_mult: float = Field(default=0.25, description="Tỷ lệ quy mô lệnh nhồi Tầng 2 Vàng (25% lệnh gốc)")
    gold_pyramid2_atr_sl_mult: float = Field(default=2.0, description="Hệ số ATR SL cho nhồi Tầng 2 Vàng")
    chandelier_r_threshold: float = Field(default=3.0, description="Ngưỡng lợi nhuận +3.0R để kích hoạt Chandelier Trailing")
    chandelier_atr_mult: float = Field(default=2.0, description="Hệ số ATR Trailing Stop (2.0x ATR)")

    # Alpha v3.9 Gatekept Guards (Tắt mặc định do không qua Gatekeeping trên Trend Breakout 4H)
    enable_vol_circuit_breaker: bool = Field(default=False, description="BNS Jump / ATR3/50 Breaker (REJECTED by Gatekeeping v3.9)")
    enable_microstructure_guards: bool = Field(default=False, description="Rollover / Dynamic Spread / SL Deadband (REJECTED by Gatekeeping v3.9)")

    # MT5 Execution Bridge (Windows Node)
    mt5_bridge_tick_sub_endpoint: str = Field(default="tcp://127.0.0.1:5556", description="ZeroMQ PUB/SUB stream tick")
    mt5_bridge_order_rest_url: str = Field(default="http://127.0.0.1:8000", description="FastAPI REST endpoint gửi lệnh")
    mt5_bridge_auth_token: str = Field(default="")

    # Dual-Market Configuration & MT5 Gatekept Symbols
    enable_crypto: bool = Field(default=True, description="Kích hoạt thị trường Crypto (Binance)")
    enable_gold: bool = Field(default=True, description="Kích hoạt thị trường Vàng XAUUSD (MT5)")
    mt5_symbols: list[str] = Field(
        default=["XAUUSD"],
        description="Danh sách symbols MT5 vượt qua Gatekeeping (XAUUSD đạt chuẩn; USTEC & USDJPY bị loại)"
    )

    # MT5 Direct Connection Credentials & Parameters
    mt5_account: Optional[int] = Field(default=None, description="MT5 Account Number / Login")
    mt5_password: Optional[str] = Field(default=None, description="MT5 Account Password")
    mt5_server: Optional[str] = Field(default="MetaQuotes-Demo", description="MT5 Server Name")
    mt5_path: Optional[str] = Field(default="C:/Program Files/MetaTrader 5/terminal64.exe", description="Đường dẫn file terminal64.exe")
    gold_symbol: str = Field(default="XAUUSD", description="Symbol Vàng trên MT5")
    gold_magic_number: int = Field(default=202604, description="Magic number nhận diện lệnh của bot")
    gold_risk_per_trade: float = Field(default=0.012, description="1.20% rủi ro tài khoản cho mỗi lệnh Vàng (Alpha v3.6)")

    # Macro LLM (Soft Filter)
    gemini_api_key: Optional[str] = Field(default="", description="Google AI Studio API Key")
    groq_api_key: Optional[str] = Field(default="", description="Groq LPU API Key (Llama 3 / DeepSeek)")
    llm_provider: str = Field(default="groq", description="Provider ưu tiên: groq hoặc gemini")

    # Ops Notifications (Discord Webhook & Telegram)
    discord_webhook_url: Optional[str] = Field(default=None, description="Discord Channel Webhook URL")
    telegram_bot_token: Optional[str] = Field(default=None)
    telegram_chat_id: Optional[str] = Field(default=None)

    # Web UI / Control Center & SQLite Store
    enable_web_ui: bool = Field(default=True, description="Kích hoạt Web UI Control Center")
    web_ui_port: int = Field(default=8000, description="Cổng dịch vụ Web UI / API")
    dashboard_pin: str = Field(default="1234", description="Mã PIN bảo mật điều khiển Trading Desk")
    sqlite_db_path: str = Field(default="data/trading_bot.db", description="Đường dẫn file SQLite Database")

settings = Settings()
