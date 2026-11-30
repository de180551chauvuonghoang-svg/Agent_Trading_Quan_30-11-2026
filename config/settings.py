"""
Proxy để đảm bảo tương thích ngược: import cấu hình từ src.config.settings
"""
from src.config.settings import settings, Settings

__all__ = ["settings", "Settings"]
