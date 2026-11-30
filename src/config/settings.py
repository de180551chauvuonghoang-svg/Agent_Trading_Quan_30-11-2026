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

    # Hard News Filter (ForexFactory Public JSON)
    forexfactory_calendar_url: str = Field(
        default="https://nfs.faireconomy.media/ff_calendar_thisweek.json",
        description="Public JSON endpoint của lịch kinh tế ForexFactory"
    )
    news_buffer_before_min: int = Field(default=30, description="Khóa lệnh trước tin đỏ (phút)")
    news_buffer_after_min: int = Field(default=15, description="Mở khóa sau tin đỏ (phút)")
    news_cache_ttl_sec: int = Field(default=3600 * 4, description="TTL cache lịch tin tức trong Redis (giây)")

    # Risk Management & Circuit Breaker
    max_account_risk_per_trade: float = Field(default=0.01, description="1% rủi ro tài khoản / lệnh")
    daily_max_drawdown: float = Field(default=0.03, description="Ngắt mạch khẩn cấp khi lỗ 3% trong ngày")
    max_concurrent_trades: int = Field(default=3)
    state_reconciliation_interval_sec: int = Field(default=30)

    # MT5 Execution Bridge (Windows Node - Cho Phase 4)
    mt5_bridge_tick_sub_endpoint: str = Field(default="tcp://127.0.0.1:5556", description="ZeroMQ PUB/SUB stream tick")
    mt5_bridge_order_rest_url: str = Field(default="http://127.0.0.1:8000", description="FastAPI REST endpoint gửi lệnh")
    mt5_bridge_auth_token: str = Field(default="")

    # Macro LLM (Soft Filter)
    gemini_api_key: Optional[str] = Field(default="", description="Google AI Studio API Key")
    groq_api_key: Optional[str] = Field(default="", description="Groq LPU API Key (Llama 3 / DeepSeek)")
    llm_provider: str = Field(default="groq", description="Provider ưu tiên: groq hoặc gemini")

    # Ops Notifications (Discord Webhook & Telegram)
    discord_webhook_url: Optional[str] = Field(default=None, description="Discord Channel Webhook URL")
    telegram_bot_token: Optional[str] = Field(default=None)
    telegram_chat_id: Optional[str] = Field(default=None)

settings = Settings()
