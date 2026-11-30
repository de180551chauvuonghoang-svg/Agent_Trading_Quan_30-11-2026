import asyncio
import io
import pandas as pd
import pytest
from datetime import datetime, timezone
from httpx import AsyncClient, ASGITransport

from src.database.sqlite_store import SQLiteStore, classify_losing_trade
from src.backtest.gold_engine import GoldBacktestEngine
from src.api.server import app
import src.api.server as api_server
from src.config.settings import settings


# =====================================================================
# 1. TEST LOSS POST-MORTEM CLASSIFIER (5 CATEGORIES)
# =====================================================================
def test_loss_classifier_categories():
    """Kiểm tra logic phân loại 5 nhóm lệnh thua của Alpha v3.7."""
    # Lệnh thắng -> Không phân loại (None)
    assert classify_losing_trade(net_pnl=50.0, gross_pnl=55.0, pyramid_level=0, holding_bars=5, mfe_r=2.0) is None

    # Nhóm 5: FEE_SWAP_DRAG (Gross dương nhưng Net âm do phí/swap)
    cat_fee = classify_losing_trade(
        net_pnl=-5.0, gross_pnl=10.0, pyramid_level=0, holding_bars=4, mfe_r=0.6
    )
    assert cat_fee == "FEE_SWAP_DRAG"

    # Nhóm 3: PYRAMID_PULLBACK_STOP (Lệnh nhồi pyramid_level >= 1 bị dính SL)
    cat_pyr = classify_losing_trade(
        net_pnl=-30.0, gross_pnl=-25.0, pyramid_level=1, holding_bars=5, mfe_r=0.4
    )
    assert cat_pyr == "PYRAMID_PULLBACK_STOP"

    cat_pyr2 = classify_losing_trade(
        net_pnl=-15.0, gross_pnl=-12.0, pyramid_level=2, holding_bars=2, mfe_r=0.3
    )
    assert cat_pyr2 == "PYRAMID_PULLBACK_STOP"

    # Nhóm 2: PROFIT_GIVEBACK_PRE_BE (Lãi từng >= +1.0R nhưng bị giật SL trước khi chạm ngưỡng +1.5R Breakeven)
    cat_giveback = classify_losing_trade(
        net_pnl=-40.0, gross_pnl=-38.0, pyramid_level=0, holding_bars=8, mfe_r=1.2
    )
    assert cat_giveback == "PROFIT_GIVEBACK_PRE_BE"

    # Nhóm 1: FALSE_BREAKOUT_WHIPSAW (Cắn SL nhanh <= 3 nến, mfe_r < 0.5R)
    cat_whipsaw = classify_losing_trade(
        net_pnl=-37.5, gross_pnl=-35.0, pyramid_level=0, holding_bars=2, mfe_r=0.2
    )
    assert cat_whipsaw == "FALSE_BREAKOUT_WHIPSAW"

    # Nhóm 4: TREND_EXHAUSTION_CHOP (Giữ lệnh > 10 nến giằng co rồi mới chạm SL)
    cat_chop = classify_losing_trade(
        net_pnl=-37.5, gross_pnl=-35.0, pyramid_level=0, holding_bars=15, mfe_r=0.7
    )
    assert cat_chop == "TREND_EXHAUSTION_CHOP"

    # Nhóm mặc định: OTHER_LOSS (Không thỏa mãn 5 nhóm trên)
    cat_other = classify_losing_trade(
        net_pnl=-37.5, gross_pnl=-35.0, pyramid_level=0, holding_bars=6, mfe_r=0.7
    )
    assert cat_other == "OTHER_LOSS"


# =====================================================================
# 2. TEST SQLITE SCHEMA MIGRATION & POST-MORTEM DB
# =====================================================================
@pytest.mark.asyncio
async def test_sqlite_v37_migration_and_postmortem(tmp_path):
    """Kiểm tra SQLite migration tự động thêm 7 cột Alpha v3.7 và lưu Lesson Note."""
    db_file = tmp_path / "test_v37.db"
    store = SQLiteStore(str(db_file))
    await store.initialize()

    # Ghi 1 lệnh thắng và 2 lệnh thua thuộc các nhóm khác nhau
    now = datetime.now(timezone.utc)
    t1_id = await store.record_closed_trade(
        market="CRYPTO",
        symbol="BTCUSDT",
        side="BUY",
        entry_time=now,
        exit_time=now,
        entry_price=60000.0,
        exit_price=63000.0,
        size=0.1,
        gross_pnl=300.0,
        fee_or_spread=5.0,
        funding_or_swap=0.0,
        net_pnl=295.0,
        r_multiple=2.5,
        is_pyramid=False,
        pyramid_level=0,
        adx_at_entry=26.5,
        holding_bars=12,
        mfe_r=3.0,
        mae_r=0.2,
        exit_reason="TP_CHANDELIER",
    )

    t2_id = await store.record_closed_trade(
        market="GOLD",
        symbol="XAUUSD",
        side="BUY",
        entry_time=now,
        exit_time=now,
        entry_price=2600.0,
        exit_price=2585.0,
        size=0.05,
        gross_pnl=-75.0,
        fee_or_spread=2.0,
        funding_or_swap=1.0,
        net_pnl=-78.0,
        r_multiple=-1.0,
        is_pyramid=False,
        pyramid_level=0,
        adx_at_entry=19.8,
        holding_bars=2,
        mfe_r=0.1,
        mae_r=-1.0,
        exit_reason="SL_INITIAL",
    )

    t3_id = await store.record_closed_trade(
        market="GOLD",
        symbol="XAUUSD",
        side="BUY",
        entry_time=now,
        exit_time=now,
        entry_price=2630.0,
        exit_price=2620.0,
        size=0.02,
        gross_pnl=-20.0,
        fee_or_spread=1.0,
        funding_or_swap=0.5,
        net_pnl=-21.5,
        r_multiple=-0.8,
        is_pyramid=True,
        pyramid_level=2,
        adx_at_entry=32.0,
        holding_bars=4,
        mfe_r=0.4,
        mae_r=-0.8,
        exit_reason="SL_PYRAMID_STOP",
    )

    # Kiểm tra phân loại tự động
    trades_res = await store.get_closed_trades(limit=10)
    assert trades_res["total"] == 3
    t2_row = next(t for t in trades_res["trades"] if t["id"] == t2_id)
    assert t2_row["loss_category"] == "FALSE_BREAKOUT_WHIPSAW"

    t3_row = next(t for t in trades_res["trades"] if t["id"] == t3_id)
    assert t3_row["loss_category"] == "PYRAMID_PULLBACK_STOP"
    assert t3_row["pyramid_level"] == 2

    # Cập nhật Lesson Note
    lesson_text = "Né vào lệnh khi ADX < 20 và tin Non-Farm sắp ra trong 30 phút."
    updated = await store.update_trade_lesson_note(t2_id, lesson_text)
    assert updated is True

    t2_after = (await store.get_closed_trades(limit=10))["trades"]
    t2_updated = next(t for t in t2_after if t["id"] == t2_id)
    assert t2_updated["lesson_note"] == lesson_text

    # Kiểm tra Loss Post-Mortem Analytics aggregation
    analytics = await store.get_loss_postmortem_analytics()
    assert analytics["total_losing_trades"] == 2
    assert analytics["total_loss_amount"] > 0
    categories = [c["category"] for c in analytics["category_breakdown"]]
    assert "FALSE_BREAKOUT_WHIPSAW" in categories
    assert "PYRAMID_PULLBACK_STOP" in categories
    assert len(analytics["recommendations"]) > 0

    # Kiểm tra export DataFrame
    df = await store.get_all_closed_trades_df()
    assert len(df) == 3
    assert "loss_category" in df.columns
    assert "lesson_note" in df.columns
    assert "pyramid_level" in df.columns


# =====================================================================
# 3. TEST FASTAPI POST-MORTEM & EXPORT ENDPOINTS
# =====================================================================
@pytest.mark.asyncio
async def test_fastapi_v37_endpoints(tmp_path):
    """Kiểm tra các endpoints mới: /api/trades/export.csv, /api/analytics/loss-postmortem, /api/trades/{id}/note."""
    db_file = tmp_path / "test_api_v37.db"
    store = SQLiteStore(str(db_file))
    await store.initialize()

    orig_store = api_server.sqlite_store
    api_server.sqlite_store = store

    try:
        now = datetime.now(timezone.utc)
        t_id = await store.record_closed_trade(
            market="GOLD",
            symbol="XAUUSD",
            side="SELL",
            entry_time=now,
            exit_time=now,
            entry_price=2700.0,
            exit_price=2715.0,
            size=0.03,
            gross_pnl=-45.0,
            fee_or_spread=1.5,
            funding_or_swap=0.0,
            net_pnl=-46.5,
            r_multiple=-1.0,
            is_pyramid=False,
            pyramid_level=0,
            adx_at_entry=18.0,
            holding_bars=1,
            mfe_r=0.0,
            mae_r=-1.0,
            exit_reason="SL_INITIAL",
        )

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            # 1. Test GET /api/analytics/loss-postmortem
            resp_pm = await client.get("/api/analytics/loss-postmortem")
            assert resp_pm.status_code == 200
            data_pm = resp_pm.json()
            assert data_pm["total_losing_trades"] == 1
            assert "recommendations" in data_pm

            # 2. Test GET /api/trades/export.csv
            resp_csv = await client.get("/api/trades/export.csv")
            assert resp_csv.status_code == 200
            assert "text/csv" in resp_csv.headers["content-type"]
            csv_lines = resp_csv.text.strip().split("\n")
            assert len(csv_lines) >= 2  # Header + 1 record
            assert "loss_category" in csv_lines[0]
            assert "pyramid_level" in csv_lines[0]

            # 3. Test POST /api/trades/{id}/note không có PIN -> 401
            resp_note_no_auth = await client.post(
                f"/api/trades/{t_id}/note",
                json={"lesson_note": "Test lesson without PIN"}
            )
            assert resp_note_no_auth.status_code == 401

            # 4. Test POST /api/trades/{id}/note có PIN đúng -> 200
            resp_note_auth = await client.post(
                f"/api/trades/{t_id}/note",
                json={"lesson_note": "Bài học: Tránh vào lệnh khi ADX dưới 20"},
                headers={"X-Dashboard-Pin": settings.dashboard_pin}
            )
            assert resp_note_auth.status_code == 200
            assert resp_note_auth.json()["success"] is True

            # 5. Test POST với trade ID không tồn tại -> 404
            resp_not_found = await client.post(
                "/api/trades/99999/note",
                json={"lesson_note": "Trade ảo"},
                headers={"X-Dashboard-Pin": settings.dashboard_pin}
            )
            assert resp_not_found.status_code == 404

    finally:
        api_server.sqlite_store = orig_store


# =====================================================================
# 4. TEST GOLD MULTI-STAGE PYRAMIDING & CASH ZERO-LEAK RECONCILIATION
# =====================================================================
def test_gold_multi_stage_pyramiding_accounting():
    """
    Kiểm thử cơ chế Nhồi Lệnh Đa Tầng (2-Stage Pyramiding) cho Vàng:
    - Tier 1: +1.5R (50% lot, BE base)
    - Tier 2: +2.5R (25% lot, BE Tier 1)
    - Trailing Chandelier: +3.0R (2.0x ATR)
    - Kiểm toán sai số kế toán Discrepancy = $0.000000
    """
    dates = pd.date_range("2024-01-01", periods=60, freq="4h", tz="UTC")
    closes = [2000.0]
    for i in range(1, 60):
        if i < 40:
            closes.append(closes[-1] + 10.0)  # Xu hướng tăng mạnh đều đặn
        else:
            closes.append(closes[-1] - 15.0)  # Đảo chiều để hit SL Chandelier

    highs = [c + 5.0 for c in closes]
    lows = [c - 5.0 for c in closes]
    opens = [c - 2.0 for c in closes]
    volumes = [1000.0] * 60

    eval_df = pd.DataFrame({
        "open": opens,
        "high": highs,
        "low": lows,
        "close": closes,
        "volume": volumes,
    }, index=dates)

    # Tạo signals_df với 1 lệnh Long tại bar 5, ATR = 10.0
    signals_df = pd.DataFrame(index=dates)
    signals_df["signal"] = "HOLD"
    signals_df.loc[dates[5], "signal"] = "BUY"
    signals_df["exit_long"] = False
    signals_df["exit_short"] = False
    signals_df["session_close"] = False
    signals_df["atr"] = 10.0

    engine_2pyr = GoldBacktestEngine(
        initial_capital=5000.0,
        risk_per_trade=0.0075,
        enable_pyramiding=True,
        enable_chandelier=True,
        gold_max_pyramids=2,
        pyramid_r_threshold=1.5,
        pyramid_size_mult=0.5,
        pyramid2_r_threshold=2.5,
        pyramid2_size_mult=0.25,
        chandelier_r_threshold=3.0,
        chandelier_atr_mult=2.0,
    )

    metrics, equity_df, closed_trades = engine_2pyr.run(eval_df, signals_df)

    # 1. Kiểm tra đối soát sai số kế toán tuyệt đối
    total_trade_pnl = sum(t.net_pnl for t in closed_trades)
    equity_change = metrics.final_equity - metrics.initial_capital
    discrepancy = abs(equity_change - total_trade_pnl)
    assert discrepancy < 1e-6, f"Sai số kế toán vi phạm zero-leak: Discrepancy = ${discrepancy:.6f}"

    # 2. Kiểm tra nếu có trade nhồi lệnh thì pyramid_level được ghi nhận chính xác
    pyramid_trades = [t for t in closed_trades if t.is_pyramid]
    assert len(pyramid_trades) > 0, "Cần có ít nhất 1 lệnh nhồi được kích hoạt trong sóng tăng"
    levels = {pt.pyramid_level for pt in pyramid_trades}
    assert 1 in levels or 2 in levels
