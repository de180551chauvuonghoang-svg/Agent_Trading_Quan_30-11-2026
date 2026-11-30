from typing import Optional
import asyncpg
from src.core.logging import logger

_db_pool: Optional[asyncpg.Pool] = None

async def get_db_pool(dsn: str, min_size: int = 2, max_size: int = 10) -> asyncpg.Pool:
    global _db_pool
    if _db_pool is None:
        logger.info("Khởi tạo PostgreSQL/TimescaleDB connection pool...")
        _db_pool = await asyncpg.create_pool(
            dsn=dsn,
            min_size=min_size,
            max_size=max_size,
            command_timeout=60,
        )
    return _db_pool

async def close_db_pool():
    global _db_pool
    if _db_pool is not None:
        logger.info("Đóng PostgreSQL/TimescaleDB pool...")
        await _db_pool.close()
        _db_pool = None
