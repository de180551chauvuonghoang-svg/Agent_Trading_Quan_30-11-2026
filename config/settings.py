from pydantic_settings import BaseSettings
from pydantic import Field

class Settings(BaseSettings):
    # Core
    system_env: str = Field(default="development")
    log_level: str = Field(default="INFO")

    # Crypto
    crypto_exchange: str = Field(default="binance")
    crypto_api_key: str = Field(default="")
    crypto_api_secret: str = Field(default="")
    crypto_testnet: bool = Field(default=True)

    # MT5 Execution Bridge (ZeroMQ)
    mt5_bridge_pub_endpoint: str = Field(default="tcp://127.0.0.1:5556")
    mt5_bridge_req_endpoint: str = Field(default="tcp://127.0.0.1:5557")
    mt5_bridge_secret_token: str = Field(default="")

    # MT5 Local Host config (dùng riêng trên Windows Bridge service)
    mt5_account: int = Field(default=0)
    mt5_password: str = Field(default="")
    mt5_server: str = Field(default="")
    mt5_path: str = Field(default="")

    # Risk Management & Reconciliation
    max_risk_per_trade: float = Field(default=0.01)
    daily_max_drawdown: float = Field(default=0.03)
    max_concurrent_trades: int = Field(default=3)
    state_reconciliation_interval_sec: int = Field(default=30)

    # News & Macro Filter
    news_lock_minutes_before: int = Field(default=30)
    news_lock_minutes_after: int = Field(default=15)
    llm_macro_cron_hours: int = Field(default=2)
    gemini_api_key: str = Field(default="")

    # Databases & Alerts
    redis_url: str = Field(default="redis://127.0.0.1:6379/0")
    timescale_url: str = Field(default="postgresql://quant:password@127.0.0.1:5432/quant_db")
    telegram_bot_token: str = Field(default="")
    telegram_chat_id: str = Field(default="")

    class Config:
        env_file = "config/.env"
        extra = "ignore"

settings = Settings()
