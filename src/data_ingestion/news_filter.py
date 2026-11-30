import json
from datetime import datetime, timezone, timedelta
from pathlib import Path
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
        self._redis_disabled = False if redis_client is not None else False
        self._in_memory_cache: List[ForexFactoryEvent] = []
        self._local_cache_path = Path("data/economic_calendar.json")
        self._last_fetch_attempt: Optional[datetime] = None
        self._last_success_fetch: Optional[datetime] = None
        self._fetch_cooldown_sec = 300  # Tối thiểu 5 phút giữa các lần request mạng

        # Tải sẵn cache từ file cục bộ nếu có
        self._load_local_file_cache()

    def _load_local_file_cache(self) -> None:
        """Nạp dữ liệu từ file JSON cục bộ data/economic_calendar.json nếu có."""
        if self._in_memory_cache:
            return
        if self._local_cache_path.exists():
            try:
                with open(self._local_cache_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    events = []
                    for item in data:
                        impact = item.get("impact", "").strip().capitalize()
                        country = item.get("country", "").strip().upper()
                        if impact == "High" and country in (self.target_currency, "ALL"):
                            events.append(ForexFactoryEvent.from_api_dict(item))
                    events.sort(key=lambda x: x.date)
                    self._in_memory_cache = events
                    logger.debug(f"[NEWS] Đã nạp {len(events)} sự kiện High Impact từ cache file cục bộ.")
            except Exception as e:
                logger.debug(f"[NEWS] Không thể đọc cache file cục bộ: {e}")

    def _save_local_file_cache(self, raw_events: List[Dict[str, Any]]) -> None:
        """Lưu lại raw events vào file JSON cục bộ để tái sử dụng khi offline / rate limit."""
        try:
            self._local_cache_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self._local_cache_path, "w", encoding="utf-8") as f:
                json.dump(raw_events, f, indent=2, ensure_ascii=False)
        except Exception as e:
            logger.debug(f"[NEWS] Không thể lưu cache file cục bộ: {e}")

    @property
    def _events(self) -> List[ForexFactoryEvent]:
        return self._in_memory_cache

    @property
    def redis_client(self) -> Optional[aioredis.Redis]:
        return self._redis

    @redis_client.setter
    def redis_client(self, client: Optional[aioredis.Redis]):
        self._redis = client
        self._redis_disabled = (client is None)

    async def get_economic_calendar(self) -> List[ForexFactoryEvent]:
        """Tải và lưu cache toàn bộ sự kiện lịch kinh tế."""
        return await self.get_cached_high_impact_events()

    async def _get_redis(self) -> Optional[aioredis.Redis]:
        if self._redis_disabled:
            return None
        if self._redis is not None:
            return self._redis
        try:
            client = await get_redis_client(settings.redis_url)
            # Kiểm tra ping nhanh 1s
            await client.ping()
            self._redis = client
            return self._redis
        except Exception:
            self._redis_disabled = True
            logger.debug("Redis không khả dụng cho HardNewsFilter. Chuyển sang in-memory cache hoàn toàn.")
            return None

    async def fetch_and_cache_events(self, client: Optional[httpx.AsyncClient] = None) -> List[ForexFactoryEvent]:
        """
        Gọi public endpoint ForexFactory JSON, lọc các tin High impact ảnh hưởng đến USD,
        parse qua Pydantic model và lưu vào cache kèm rate limiting backoff.
        """
        now = datetime.now(timezone.utc)

        # Tránh spam HTTP nếu vừa thử trong vòng cooldown
        if client is None and self._last_fetch_attempt is not None:
            elapsed = (now - self._last_fetch_attempt).total_seconds()
            if elapsed < self._fetch_cooldown_sec:
                logger.debug(f"[NEWS] Bỏ qua fetch mạng do đang trong cooldown ({elapsed:.0f}/{self._fetch_cooldown_sec}s).")
                return self._in_memory_cache

        self._last_fetch_attempt = now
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
            self._last_success_fetch = now
            logger.info(f"Đã lọc được {len(filtered_events)} sự kiện High Impact ({self.target_currency}).")

            # Lưu vào file cục bộ và Redis
            self._save_local_file_cache(raw_events)
            redis_conn = await self._get_redis()
            if redis_conn:
                try:
                    serialized = json.dumps([ev.model_dump(mode="json") for ev in filtered_events])
                    await redis_conn.set(self.REDIS_KEY_HIGH_EVENTS, serialized, ex=self.cache_ttl_sec)
                    logger.debug(f"Đã lưu cache sự kiện vào Redis (Key: {self.REDIS_KEY_HIGH_EVENTS}, TTL: {self.cache_ttl_sec}s)")
                except Exception:
                    pass

            return filtered_events

        except Exception as e:
            logger.warning(f"Lịch kinh tế ForexFactory tạm thời bị giới hạn hoặc lỗi mạng: {e}. Sử dụng cache an toàn.")
            if not self._in_memory_cache:
                self._load_local_file_cache()
            return self._in_memory_cache

    async def get_cached_high_impact_events(self) -> List[ForexFactoryEvent]:
        """
        Lấy danh sách sự kiện từ cache, ưu tiên in-memory cache, sau đó file/Redis cache.
        Chỉ gọi mạng nếu cache rỗng hoặc đã hết hạn TTL.
        """
        now = datetime.now(timezone.utc)

        # 1. Nếu in-memory cache còn hiệu lực (trong vòng TTL), dùng luôn
        if self._in_memory_cache and self._last_success_fetch is not None:
            if (now - self._last_success_fetch).total_seconds() < self.cache_ttl_sec:
                return self._in_memory_cache

        # 2. Thử đọc Redis nếu khả dụng
        redis_conn = await self._get_redis()
        if redis_conn:
            try:
                cached_data = await redis_conn.get(self.REDIS_KEY_HIGH_EVENTS)
                if cached_data:
                    items = json.loads(cached_data)
                    events = [ForexFactoryEvent(**item) for item in items]
                    self._in_memory_cache = events
                    self._last_success_fetch = now
                    return events
            except Exception as e:
                logger.debug(f"Lỗi đọc cache Redis: {e}")

        # 3. Thử nạp từ file cục bộ nếu memory cache vẫn rỗng
        if not self._in_memory_cache:
            self._load_local_file_cache()

        # 4. Nếu vẫn rỗng và đã qua cooldown 5 phút, mới fetch mạng
        if not self._in_memory_cache:
            if self._last_fetch_attempt is None or (now - self._last_fetch_attempt).total_seconds() >= self._fetch_cooldown_sec:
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
