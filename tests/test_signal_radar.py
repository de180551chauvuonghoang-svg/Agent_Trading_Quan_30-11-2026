import pandas as pd
import numpy as np
import pytest
from datetime import datetime, timezone
from httpx import AsyncClient, ASGITransport

from src.api.signal_radar import (
    compute_indicators_from_buffers,
    evaluate_symbol_readiness,
    compute_position_next_milestone,
    SignalRadarScanner,
    signal_radar_scanner,
)
from src.api.server import app
from src.config.settings import settings


def _make_synthetic_buffers(base_price: float = 100.0, trend: str = "UP"):
    """Tạo bộ đệm 4H và 1D giả lập cho kiểm thử Signal Radar."""
    dates_1d = pd.date_range("2025-01-01", periods=250, freq="1D", tz="UTC")
    dates_4h = pd.date_range("2025-08-01", periods=100, freq="4h", tz="UTC")

    if trend == "UP":
        closes_1d = np.linspace(base_price * 0.7, base_price * 0.95, 250)
        closes_4h = np.linspace(base_price * 0.9, base_price * 1.0, 100)
    else:
        closes_1d = np.linspace(base_price * 1.3, base_price * 1.05, 250)
        closes_4h = np.linspace(base_price * 1.1, base_price * 1.0, 100)

    df_1d = pd.DataFrame(
        {
            "open": closes_1d,
            "high": closes_1d + 1.0,
            "low": closes_1d - 1.0,
            "close": closes_1d,
            "volume": 1000.0,
        },
        index=dates_1d,
    )
    df_4h = pd.DataFrame(
        {
            "open": closes_4h,
            "high": closes_4h + 1.5,
            "low": closes_4h - 1.5,
            "close": closes_4h,
            "volume": 500.0,
        },
        index=dates_4h,
    )
    return df_4h, df_1d


# =====================================================================
# 1. TEST READINESS SCORE & LIVE BREAKOUT (LONG & SHORT)
# =====================================================================
def test_signal_radar_long_and_short_breakout():
    """Kiểm chứng tính toán readiness_score và is_live_breakout cho cả chiều LONG và SHORT."""
    ind_long = {
        "daily_ema200_prev": 90000.0,
        "donchian_high_20": 98000.0,
        "donchian_low_20": 92000.0,
        "atr_14": 1000.0,
        "adx_14": 28.5,
        "last_closed_price": 97500.0,
    }

    # Case 1: LONG Live Breakout (Giá vượt cản Donchian High 20 + ADX >= 20)
    snap_long_bo = evaluate_symbol_readiness(
        symbol="BTCUSDT",
        market="CRYPTO",
        current_price=98200.0,
        indicators=ind_long,
    )
    assert snap_long_bo["macro_bias"] == "LONG"
    assert snap_long_bo["adx_passed"] is True
    assert snap_long_bo["is_live_breakout"] is True
    assert snap_long_bo["distance_pct"] < 0
    assert snap_long_bo["status"] == "IMMINENT"
    assert 95 <= snap_long_bo["readiness_score"] <= 100

    # Case 2: LONG Watchlist (Cách cản 0.6 ATR -> 60-84 điểm)
    snap_long_watch = evaluate_symbol_readiness(
        symbol="BTCUSDT",
        market="CRYPTO",
        current_price=97400.0,  # cách 600 = 0.6 ATR
        indicators=ind_long,
    )
    assert snap_long_watch["is_live_breakout"] is False
    assert snap_long_watch["status"] == "WATCHLIST"
    assert 60 <= snap_long_watch["readiness_score"] <= 84

    # Case 3: SHORT Live Breakout (Giá < EMA200 và thủng Donchian Low 20)
    ind_short = {
        "daily_ema200_prev": 3500.0,
        "donchian_high_20": 3200.0,
        "donchian_low_20": 3000.0,
        "atr_14": 50.0,
        "adx_14": 25.0,
        "last_closed_price": 3020.0,
    }
    snap_short_bo = evaluate_symbol_readiness(
        symbol="ETHUSDT",
        market="CRYPTO",
        current_price=2990.0,  # thủng 3000
        indicators=ind_short,
    )
    assert snap_short_bo["macro_bias"] == "SHORT"
    assert snap_short_bo["is_live_breakout"] is True
    assert snap_short_bo["distance_pct"] < 0
    assert snap_short_bo["status"] == "IMMINENT"
    assert 95 <= snap_short_bo["readiness_score"] <= 100

    # Case 4: LOW_ADX (ADX < 20 -> giới hạn tối đa 45 điểm)
    ind_low_adx = {**ind_long, "adx_14": 16.5}
    snap_low_adx = evaluate_symbol_readiness(
        symbol="BTCUSDT",
        market="CRYPTO",
        current_price=98200.0,
        indicators=ind_low_adx,
    )
    assert snap_low_adx["adx_passed"] is False
    assert snap_low_adx["is_live_breakout"] is False
    assert snap_low_adx["status"] == "LOW_ADX"
    assert snap_low_adx["readiness_score"] <= 45


# =====================================================================
# 2. TEST BLOCKING LOGIC (DIRECTIONAL CAP = 2 & NEWS BLACKOUT)
# =====================================================================
def test_signal_radar_blocking_rules():
    """Kiểm chứng chặn đúng status = BLOCKED khi chạm trần MAX_DIRECTIONAL_POSITIONS = 2 hoặc dính News Blackout."""
    ind = {
        "daily_ema200_prev": 100.0,
        "donchian_high_20": 110.0,
        "donchian_low_20": 95.0,
        "atr_14": 2.0,
        "adx_14": 26.0,
        "last_closed_price": 109.5,
    }

    # Chạm trần 2 lệnh cùng chiều LONG
    snap_dir_cap = evaluate_symbol_readiness(
        symbol="SOLUSDT",
        market="CRYPTO",
        current_price=110.5,
        indicators=ind,
        crypto_long_count=2,
        max_directional_positions=2,
    )
    assert snap_dir_cap["can_enter"] is False
    assert snap_dir_cap["status"] == "BLOCKED"
    assert "2 lệnh cùng chiều" in snap_dir_cap["block_reason"]

    # Dính Tin đỏ News Blackout
    snap_news = evaluate_symbol_readiness(
        symbol="XAUUSD",
        market="GOLD",
        current_price=110.5,
        indicators=ind,
        is_news_blackout=True,
    )
    assert snap_news["can_enter"] is False
    assert snap_news["status"] == "BLOCKED"
    assert "News Blackout" in snap_news["block_reason"]

    # Đã có vị thế mở -> IN_POSITION
    snap_in_pos = evaluate_symbol_readiness(
        symbol="BTCUSDT",
        market="CRYPTO",
        current_price=110.5,
        indicators=ind,
        has_open_position=True,
    )
    assert snap_in_pos["status"] == "IN_POSITION"


# =====================================================================
# 3. TEST API ENDPOINT GET /api/signal-radar (8 SYMBOLS SORTED DESC)
# =====================================================================
@pytest.mark.asyncio
async def test_api_signal_radar_returns_8_sorted_symbols():
    """Kiểm chứng Endpoint GET /api/signal-radar trả về đủ 8 mã sắp xếp giảm dần theo readiness_score."""
    scanner = SignalRadarScanner()
    crypto_4h = {}
    crypto_1d = {}
    crypto_px = {}

    for i, sym in enumerate(settings.portfolio_symbols):
        df4, df1 = _make_synthetic_buffers(base_price=100.0 + i * 10.0, trend="UP")
        crypto_4h[sym] = df4
        crypto_1d[sym] = df1
        # Tạo độ giãn khoảng cách khác nhau để kiểm tra thứ tự sắp xếp
        last_high = float(df4.iloc[-20:]["high"].max())
        crypto_px[sym] = last_high + 1.0 if i == 0 else last_high - (i * 0.5)

    g4, g1 = _make_synthetic_buffers(base_price=2600.0, trend="UP")
    g_px = float(g4.iloc[-20:]["high"].max()) + 2.0

    # Cập nhật vào global signal_radar_scanner
    payload = signal_radar_scanner.scan_all(
        crypto_buffers_4h=crypto_4h,
        crypto_buffers_1d=crypto_1d,
        crypto_prices=crypto_px,
        gold_buffer_4h=g4,
        gold_buffer_1d=g1,
        gold_price=g_px,
        open_crypto_positions=[],
        open_gold_positions=[],
        enable_crypto=True,
        enable_gold=True,
        is_news_blackout=False,
    )

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        resp = await client.get("/api/signal-radar")
        assert resp.status_code == 200
        data = resp.json()
        items = data["items"]
        assert len(items) == 8  # 7 Crypto + 1 Gold

        scores = [it["readiness_score"] for it in items]
        assert scores == sorted(scores, reverse=True)


# =====================================================================
# 4. TEST NEXT MILESTONE FORECAST FOR OPEN POSITIONS
# =====================================================================
def test_compute_position_next_milestone():
    """Kiểm tra dự báo mốc quản trị vị thế tiếp theo (BE/Pyr1, Pyr2, Chandelier)."""
    lbl1, px1 = compute_position_next_milestone(
        market="GOLD",
        side="BUY",
        entry_price=2600.0,
        initial_r=30.0,
        r_multiple=1.08,
        is_breakeven=False,
        is_pyramided=False,
        pyramid_level=0,
    )
    assert "+0.42R" in lbl1
    assert "Nhồi Tầng 1" in lbl1
    assert px1 == 2645.0

    lbl2, px2 = compute_position_next_milestone(
        market="GOLD",
        side="BUY",
        entry_price=2600.0,
        initial_r=30.0,
        r_multiple=1.85,
        is_breakeven=True,
        is_pyramided=True,
        pyramid_level=1,
    )
    assert "+0.65R" in lbl2
    assert "Nhồi Tầng 2" in lbl2
    assert px2 == 2675.0

    lbl3, px3 = compute_position_next_milestone(
        market="CRYPTO",
        side="BUY",
        entry_price=60000.0,
        initial_r=1000.0,
        r_multiple=3.2,
        is_breakeven=True,
        is_pyramided=True,
        pyramid_level=1,
    )
    assert "Chandelier" in lbl3
    assert px3 is None
