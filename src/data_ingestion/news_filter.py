import json
from datetime import datetime, timezone, timedelta
from typing import List, Optional, Dict, Any
import httpx
from pydantic import BaseModel, Field
import redis.asyncio as aioredis

from src.config.settings import settings
from src.core.logging import logger
from src.core.redis_client import get_redis_client


class ForexFactoryEvent(BaseModel):
    title: str = Field(..., description="Tên sự kiện / chỉ số kinh tế")
    country: str = Field(..., description="Quốc gia / Đồng tiền liên quan (e.g., USD, EUR)")
    date: datetime = Field(..., description="Thời gian diễn ra sự kiện (UTC aware)")
    impact: str = Field(..., description="Mức độ tác động: High, Medium, Low, Holiday")
    forecast: Optional[str] = Field(default="", description="Dự báo")
    previous: Optional[str] = Field(default="", description="Kỳ trước")

    @classmethod
    def from_api_dict(cls, data: Dict[str, Any]) -> "ForexFactoryEvent":
        # ForexFactory endpoint trả về ISO string có timezone offset (e.g. 2026-11-29T05:15:00-05:00)
        dt_str = data.get("date", "")
        dt = datetime.fromisoformat(dt_str)
        # Chuẩn hóa về UTC
        dt_utc = dt.astimezone(timezone.utc)
        return cls(
            title=data.get("title", "").strip(),
            country=data.get("country", "").strip().upper(),
            date=dt_utc,
            impact=data.get("impact", "").strip().capitalize(),
            forecast=str(data.get("forecast", "") or "").strip(),
            previous=str(data.get("previous", "") or "").strip(),
        )


class HardNewsFilter:
    REDIS_KEY_HIGH_EVENTS = "news:hard_filter:high_impact_usd"

    def __init__(
        self,
        calendar_url: Optional[str] = None,
        target_currency: str = "USD",
        buffer_before_min: Optional[int] = None,
        buffer_after_min: Optional[int] = None,
        cache_ttl_sec: Optional[int] = None,
        redis_client: Optional[aioredis.Redis] = None,
    ):
        self.calendar_url = calendar_url or settings.forexfactory_calendar_url
        self.target_currency = target_currency.upper()
        self.buffer_before_min = buffer_before_min or settings.news_buffer_before_min
        self.buffer_after_min = buffer_after_min or settings.news_buffer_after_min
        self.cache_ttl_sec = cache_ttl_sec or settings.news_cache_ttl_sec
        self._redis = redis_client
        self._in_memory_cache: List[ForexFactoryEvent] = []

    @property
    def _events(self) -> List[ForexFactoryEvent]:
        return self._in_memory_cache

    @property
    def redis_client(self) -> Optional[aioredis.Redis]:
        return self._redis

    @redis_client.setter
    def redis_client(self, client: Optional[aioredis.Redis]):
        self._redis = client

    async def get_economic_calendar(self) -> List[ForexFactoryEvent]:
        """Tải và lưu cache toàn bộ sự kiện lịch kinh tế."""
        return await self.fetch_and_cache_events()

    async def _get_redis(self) -> Optional[aioredis.Redis]:
        if self._redis is not None:
            return self._redis
        try:
            self._redis = await get_redis_client(settings.redis_url)
            return self._redis
        except Exception as e:
            logger.warning(f"Không thể kết nối Redis cho HardNewsFilter: {e}. Sử dụng in-memory cache.")
            return None

    async def fetch_and_cache_events(self, client: Optional[httpx.AsyncClient] = None) -> List[ForexFactoryEvent]:
        """
        Gọi public endpoint ForexFactory JSON, lọc các tin High impact ảnh hưởng đến USD,
        parse qua Pydantic model và lưu vào Redis kèm TTL.
        """
        logger.info(f"Đang tải lịch kinh tế từ: {self.calendar_url}")
        headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) QuantBot/2.0"}

        try:
            if client is not None:
                resp = await client.get(self.calendar_url, headers=headers, timeout=10.0)
                raw_events = resp.json()
            else:
                async with httpx.AsyncClient(timeout=10.0) as async_client:
                    resp = await async_client.get(self.calendar_url, headers=headers)
                    resp.raise_for_status()
                    raw_events = resp.json()

            filtered_events: List[ForexFactoryEvent] = []
            for item in raw_events:
                impact = item.get("impact", "").strip().capitalize()
                country = item.get("country", "").strip().upper()
                
                # Lọc tin High impact (tin đỏ) liên quan trực tiếp đến USD
                if impact == "High" and country in (self.target_currency, "ALL"):
                    event = ForexFactoryEvent.from_api_dict(item)
                    filtered_events.append(event)

            # Sắp xếp theo thứ tự thời gian tăng dần
            filtered_events.sort(key=lambda x: x.date)
            self._in_memory_cache = filtered_events
            logger.info(f"Đã lọc được {len(filtered_events)} sự kiện High Impact ({self.target_currency}).")

            # Lưu vào Redis kèm TTL
            redis_conn = await self._get_redis()
            if redis_conn:
                serialized = json.dumps([ev.model_dump(mode="json") for ev in filtered_events])
                await redis_conn.set(self.REDIS_KEY_HIGH_EVENTS, serialized, ex=self.cache_ttl_sec)
                logger.debug(f"Đã lưu cache sự kiện vào Redis (Key: {self.REDIS_KEY_HIGH_EVENTS}, TTL: {self.cache_ttl_sec}s)")

            return filtered_events

        except Exception as e:
            logger.error(f"Lỗi khi tải hoặc parse lịch kinh tế: {e}")
            # Trả về cache cũ nếu có
            return self._in_memory_cache

    async def get_cached_high_impact_events(self) -> List[ForexFactoryEvent]:
        """
        Lấy danh sách sự kiện từ Redis cache, nếu rỗng thì tự động fetch mới.
        """
        redis_conn = await self._get_redis()
        if redis_conn:
            try:
                cached_data = await redis_conn.get(self.REDIS_KEY_HIGH_EVENTS)
                if cached_data:
                    items = json.loads(cached_data)
                    events = [ForexFactoryEvent(**item) for item in items]
                    self._in_memory_cache = events
                    return events
            except Exception as e:
                logger.warning(f"Lỗi đọc cache Redis: {e}")

        if not self._in_memory_cache:
            return await self.fetch_and_cache_events()
        return self._in_memory_cache

    async def is_news_blackout(
        self,
        now: Optional[datetime] = None,
        buffer_before_min: Optional[int] = None,
        buffer_after_min: Optional[int] = None,
    ) -> bool:
        """
        Xác định xem thời điểm hiện tại có rơi vào khoảng cấm giao dịch (News Blackout Window) hay không:
        [Event_Time - buffer_before_min, Event_Time + buffer_after_min]
        """
        if now is None:
            now_utc = datetime.now(timezone.utc)
        else:
            now_utc = now if now.tzinfo is not None else now.replace(tzinfo=timezone.utc)

        before_min = buffer_before_min if buffer_before_min is not None else self.buffer_before_min
        after_min = buffer_after_min if buffer_after_min is not None else self.buffer_after_min

        before_delta = timedelta(minutes=before_min)
        after_delta = timedelta(minutes=after_min)

        events = await self.get_cached_high_impact_events()

        for ev in events:
            blackout_start = ev.date - before_delta
            blackout_end = ev.date + after_delta
            if blackout_start <= now_utc <= blackout_end:
                logger.warning(
                    f"⛔ HARD NEWS BLACKOUT KÍCH HOẠT: Sự kiện '{ev.title}' ({ev.country}) "
                    f"lúc {ev.date.isoformat()}. Khung khóa lệnh: {blackout_start.strftime('%H:%M')} -> {blackout_end.strftime('%H:%M')} UTC"
                )
                return True

        return False

    async def get_active_blackout_event(
        self,
        now: Optional[datetime] = None,
        buffer_before_min: Optional[int] = None,
        buffer_after_min: Optional[int] = None,
    ) -> Optional[ForexFactoryEvent]:
        """
        Trả về chi tiết sự kiện đang gây ra blackout (nếu có).
        """
        if now is None:
            now_utc = datetime.now(timezone.utc)
        else:
            now_utc = now if now.tzinfo is not None else now.replace(tzinfo=timezone.utc)

        before_min = buffer_before_min if buffer_before_min is not None else self.buffer_before_min
        after_min = buffer_after_min if buffer_after_min is not None else self.buffer_after_min

        before_delta = timedelta(minutes=before_min)
        after_delta = timedelta(minutes=after_min)

        events = await self.get_cached_high_impact_events()

        for ev in events:
            if (ev.date - before_delta) <= now_utc <= (ev.date + after_delta):
                return ev
        return None
