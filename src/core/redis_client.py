from typing import Optional
import redis.asyncio as aioredis
from src.core.logging import logger

_redis_pool: Optional[aioredis.Redis] = None

async def get_redis_client(redis_url: str = "redis://127.0.0.1:6379/0") -> aioredis.Redis:
    global _redis_pool
    if _redis_pool is None:
        logger.info(f"Khởi tạo Redis connection pool: {redis_url}")
        _redis_pool = aioredis.from_url(
            redis_url,
            decode_responses=True,
            socket_timeout=5.0,
            socket_connect_timeout=5.0,
        )
    return _redis_pool

async def close_redis_client():
    global _redis_pool
    if _redis_pool is not None:
        logger.info("Đóng Redis connection pool...")
        await _redis_pool.close()
        _redis_pool = None
