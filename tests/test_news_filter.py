import pytest
from datetime import datetime, timezone, timedelta
from unittest.mock import AsyncMock
from src.data_ingestion.news_filter import HardNewsFilter, ForexFactoryEvent

# Sample raw data mirroring ForexFactory JSON format
MOCK_RAW_EVENTS = [
    {
        "title": "Non-Farm Employment Change",
        "country": "USD",
        "date": "2026-12-04T08:30:00-05:00",
        "impact": "High",
        "forecast": "180K",
        "previous": "150K"
    },
    {
        "title": "Average Hourly Earnings m/m",
        "country": "USD",
        "date": "2026-12-04T08:30:00-05:00",
        "impact": "Medium",
        "forecast": "0.3%",
        "previous": "0.4%"
    },
    {
        "title": "German Prelim CPI m/m",
        "country": "EUR",
        "date": "2026-12-02T08:00:00-05:00",
        "impact": "High",
        "forecast": "0.1%",
        "previous": "0.0%"
    },
    {
        "title": "FOMC Statement",
        "country": "ALL",
        "date": "2026-12-09T14:00:00-05:00",
        "impact": "High",
        "forecast": "",
        "previous": ""
    }
]

def test_forexfactory_event_parsing():
    raw = MOCK_RAW_EVENTS[0]
    event = ForexFactoryEvent.from_api_dict(raw)
    assert event.title == "Non-Farm Employment Change"
    assert event.country == "USD"
    assert event.impact == "High"
    assert event.date.tzinfo == timezone.utc
    # 08:30:00-05:00 corresponds to 13:30:00 UTC
    assert event.date.hour == 13
    assert event.date.minute == 30

@pytest.mark.asyncio
async def test_fetch_and_filter_events():
    mock_redis = AsyncMock()
    mock_redis.set = AsyncMock(return_value=True)
    mock_redis.get = AsyncMock(return_value=None)

    filter_service = HardNewsFilter(
        target_currency="USD",
        buffer_before_min=30,
        buffer_after_min=15,
        redis_client=mock_redis
    )

    # Mock HTTP response
    mock_response = AsyncMock()
    mock_response.json = lambda: MOCK_RAW_EVENTS
    mock_response.raise_for_status = lambda: None

    mock_client = AsyncMock()
    mock_client.get = AsyncMock(return_value=mock_response)

    events = await filter_service.fetch_and_cache_events(client=mock_client)

    # Only High USD and High ALL events must be kept (EUR excluded, Medium USD excluded)
    assert len(events) == 2
    titles = [e.title for e in events]
    assert "Non-Farm Employment Change" in titles
    assert "FOMC Statement" in titles
    assert "German Prelim CPI m/m" not in titles
    assert "Average Hourly Earnings m/m" not in titles

    # Verify Redis set was called with TTL
    mock_redis.set.assert_called_once()

@pytest.mark.asyncio
async def test_is_news_blackout_logic():
    # Event time: 2026-12-04 13:30:00 UTC (NFP)
    event_time = datetime(2026, 12, 4, 13, 30, 0, tzinfo=timezone.utc)
    mock_event = ForexFactoryEvent(
        title="Non-Farm Employment Change",
        country="USD",
        date=event_time,
        impact="High",
        forecast="180K",
        previous="150K"
    )

    mock_redis = AsyncMock()
    mock_redis.get = AsyncMock(return_value=None)

    filter_service = HardNewsFilter(
        target_currency="USD",
        buffer_before_min=30,
        buffer_after_min=15,
        redis_client=mock_redis
    )
    filter_service._in_memory_cache = [mock_event]

    # Case 1: Exactly at event time -> Blackout active (True)
    assert await filter_service.is_news_blackout(now=event_time) is True

    # Case 2: 20 minutes before event time (inside 30m window) -> True
    time_before_20m = event_time - timedelta(minutes=20)
    assert await filter_service.is_news_blackout(now=time_before_20m) is True

    # Case 3: 10 minutes after event time (inside 15m window) -> True
    time_after_10m = event_time + timedelta(minutes=10)
    assert await filter_service.is_news_blackout(now=time_after_10m) is True

    # Case 4: 45 minutes before event time (outside 30m window) -> False
    time_before_45m = event_time - timedelta(minutes=45)
    assert await filter_service.is_news_blackout(now=time_before_45m) is False

    # Case 5: 25 minutes after event time (outside 15m window) -> False
    time_after_25m = event_time + timedelta(minutes=25)
    assert await filter_service.is_news_blackout(now=time_after_25m) is False
