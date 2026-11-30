import asyncio
import os
import tempfile
from pathlib import Path
import pytest
from datetime import datetime, timezone
from httpx import AsyncClient, ASGITransport

from src.database.sqlite_store import SQLiteStore
from src.api.server import app, verify_dashboard_pin
import src.api.server as api_server
from src.config.settings import settings

# -------------------------------------------------------------
# 1. Test SQLite Concurrent Read/Write under WAL Mode
# -------------------------------------------------------------
@pytest.mark.asyncio
async def test_sqlite_wal_concurrent_read_write(tmp_path):
    """Kiểm chứng SQLite ở chế độ WAL Mode: đọc ghi đồng thời qua nhiều tác vụ không bị lock."""
    db_file = tmp_path / "test_wal.db"
    store = SQLiteStore(str(db_file))
    await store.initialize()

    # Tạo 20 tác vụ ghi đồng thời
    async def _write_trade(i: int):
        await store.record_closed_trade(
            market="CRYPTO" if i % 2 == 0 else "GOLD",
            symbol="BTCUSDT" if i % 2 == 0 else "XAUUSD",
            side="BUY" if i % 3 == 0 else "SELL",
            entry_time=datetime.now(timezone.utc),
            exit_time=datetime.now(timezone.utc),
            entry_price=50000.0 + i,
            exit_price=51000.0 + i,
            size=0.1,
            gross_pnl=100.0,
            fee_or_spread=1.0,
            funding_or_swap=0.0,
            net_pnl=99.0,
            r_multiple=1.5,
            is_pyramid=(i % 5 == 0),
            exit_reason="TP",
        )

    async def _write_snapshot(i: int):
        await store.record_equity_snapshot(
            total_equity=15000.0 + i * 10,
            crypto_equity=10000.0 + i * 5,
            gold_equity=5000.0 + i * 5,
            unrealized_pnl=50.0,
            open_positions_count=2,
        )

    async def _write_event(i: int):
        await store.record_system_event(
            level="INFO",
            category="BREAKEVEN",
            message=f"Breakeven test #{i}",
            symbol="BTCUSDT",
        )

    async def _reader():
        res = await store.get_closed_trades(limit=10)
        assert res["total"] >= 0
        eq = await store.get_equity_history(limit=10)
        assert isinstance(eq, list)

    tasks = []
    for i in range(15):
        tasks.append(_write_trade(i))
        tasks.append(_write_snapshot(i))
        tasks.append(_write_event(i))
        tasks.append(_reader())

    # Chạy đồng thời toàn bộ 60 tác vụ
    await asyncio.gather(*tasks)

    # Kiểm tra số lượng đã ghi
    trades_res = await store.get_closed_trades(limit=50)
    assert trades_res["total"] == 15
    eq_res = await store.get_equity_history(limit=50)
    assert len(eq_res) == 15
    ev_res = await store.get_recent_events(limit=50)
    assert len(ev_res) == 15

# -------------------------------------------------------------
# 2. Test FastAPI Endpoints & Data Schema
# -------------------------------------------------------------
@pytest.mark.asyncio
async def test_api_overview_and_read_endpoints():
    """Kiểm tra các endpoint GET /api/overview, positions, trades, events trả về đúng schema."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # GET /api/overview
        resp = await client.get("/api/overview")
        assert resp.status_code == 200
        data = resp.json()
        assert "total_equity" in data
        assert "crypto" in data
        assert "gold" in data
        assert "news" in data
        assert "performance" in data

        # GET /api/positions
        resp_pos = await client.get("/api/positions")
        assert resp_pos.status_code == 200
        assert "positions" in resp_pos.json()

        # GET /api/trades
        resp_tr = await client.get("/api/trades?limit=10")
        assert resp_tr.status_code == 200
        assert "trades" in resp_tr.json()

        # GET /api/equity-history
        resp_eq = await client.get("/api/equity-history?limit=10")
        assert resp_eq.status_code == 200
        assert "history" in resp_eq.json()

        # GET /api/events
        resp_ev = await client.get("/api/events?limit=10")
        assert resp_ev.status_code == 200
        assert "events" in resp_ev.json()

# -------------------------------------------------------------
# 3. Test Security PIN & 401 Unauthorized Rejection
# -------------------------------------------------------------
@pytest.mark.asyncio
async def test_control_endpoints_pin_security():
    """Kiểm chứng chặn 401 Unauthorized khi thiếu hoặc sai header X-Dashboard-Pin."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # A. Thiếu Header X-Dashboard-Pin -> 401
        res_no_pin = await client.post(
            "/api/control/toggle-market",
            json={"market": "crypto", "enabled": True}
        )
        assert res_no_pin.status_code == 401

        # B. Sai PIN -> 401
        res_wrong_pin = await client.post(
            "/api/control/toggle-market",
            headers={"X-Dashboard-Pin": "9999"},
            json={"market": "crypto", "enabled": True}
        )
        assert res_wrong_pin.status_code == 401

        # C. Kill switch sai PIN -> 401
        res_kill_wrong = await client.post(
            "/api/control/kill-switch",
            headers={"X-Dashboard-Pin": "wrong_pin"},
            json={"confirmation": "KILL"}
        )
        assert res_kill_wrong.status_code == 401

        # D. Đúng PIN nhưng sai confirmation text -> 400
        res_kill_bad_text = await client.post(
            "/api/control/kill-switch",
            headers={"X-Dashboard-Pin": str(settings.dashboard_pin)},
            json={"confirmation": "NOT_KILL"}
        )
        assert res_kill_bad_text.status_code == 400

@pytest.mark.asyncio
async def test_control_toggle_market_success():
    """Kiểm chứng thực thi thành công toggle market khi cung cấp đúng mã PIN."""
    # Giả lập orchestrator instance
    class MockOrchestrator:
        def __init__(self):
            self.enable_crypto = True
            self.enable_gold = True

    mock_orch = MockOrchestrator()
    api_server.orchestrator_instance = mock_orch

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Tắt Crypto
        res = await client.post(
            "/api/control/toggle-market",
            headers={"X-Dashboard-Pin": str(settings.dashboard_pin)},
            json={"market": "crypto", "enabled": False}
        )
        assert res.status_code == 200
        assert res.json()["success"] is True
        assert mock_orch.enable_crypto is False

        # Bật lại Crypto
        res_on = await client.post(
            "/api/control/toggle-market",
            headers={"X-Dashboard-Pin": str(settings.dashboard_pin)},
            json={"market": "crypto", "enabled": True}
        )
        assert res_on.status_code == 200
        assert mock_orch.enable_crypto is True
