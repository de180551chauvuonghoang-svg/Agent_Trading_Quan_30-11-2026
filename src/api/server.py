import os
import asyncio
from datetime import datetime, timezone, timedelta
from typing import Dict, Any, List, Optional
from collections import deque
from pathlib import Path

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Header, HTTPException, Depends, Query, status, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from src.config.settings import settings
from src.config.freeze_guard import verify_freeze_integrity
from src.core.logging import logger
from src.database.sqlite_store import sqlite_store
from src.api.signal_radar import signal_radar_scanner, compute_position_next_milestone

class TradeNoteRequest(BaseModel):
    lesson_note: str

# Ring buffer lưu trữ 100 dòng log gần nhất để stream qua WebSocket
LOG_STREAM_BUFFER: deque = deque(maxlen=100)

def log_sink(message):
    try:
        record = message.record
        log_entry = {
            "time": record["time"].strftime("%H:%M:%S"),
            "level": record["level"].name,
            "message": record["message"],
        }
        LOG_STREAM_BUFFER.append(log_entry)
    except Exception:
        pass

# Đăng ký sink cho loguru
try:
    logger.add(log_sink, format="{time:HH:mm:ss} | {level} | {message}", level="INFO")
except Exception:
    pass

app = FastAPI(
    title="Quant Trading Desk Control Center",
    version="3.6.0",
    description="Alpha v3.6 Multi-Market Live Control Center & Monitoring API",
)

# CORS Middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Shared orchestrator instance (sẽ được gán khi khởi động từ main_paper.py)
orchestrator_instance = None


@app.on_event("startup")
async def _verify_code_freeze_on_startup():
    verify_freeze_integrity()

def get_orchestrator():
    return orchestrator_instance

def verify_dashboard_pin(x_dashboard_pin: Optional[str] = Header(None, alias="X-Dashboard-Pin")):
    """Xác thực mã PIN bảo mật cho mọi thao tác điều khiển nhạy cảm."""
    expected_pin = str(settings.dashboard_pin)
    if not x_dashboard_pin or str(x_dashboard_pin).strip() != expected_pin.strip():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Mã PIN bảng điều khiển không hợp lệ hoặc bị thiếu."
        )
    return True

# -------------------------------------------------------------
# Pydantic Request Models
# -------------------------------------------------------------
class ToggleMarketRequest(BaseModel):
    market: str  # "crypto" hoặc "gold"
    enabled: bool

class ClosePositionRequest(BaseModel):
    market: str  # "CRYPTO" hoặc "GOLD"
    symbol: str
    ticket: Optional[int] = None

class KillSwitchRequest(BaseModel):
    confirmation: str  # Bắt buộc là "KILL"

# -------------------------------------------------------------
# REST Endpoints
# -------------------------------------------------------------
@app.get("/api/overview")
async def get_overview():
    """Lấy toàn bộ chỉ số KPI hợp nhất, trạng thái kết nối và lịch tin đỏ."""
    orch = get_orchestrator()

    total_equity = 0.0
    crypto_equity = 0.0
    crypto_avail = 0.0
    crypto_unrealized = 0.0
    crypto_leverage = 0.0
    crypto_daily_dd = 0.0
    binance_conn = False

    gold_balance = 5000.0
    gold_equity = 5000.0
    gold_free_margin = 5000.0
    gold_unrealized = 0.0
    mt5_conn = False

    auto_entry_crypto = True
    auto_entry_gold = True

    if orch:
        auto_entry_crypto = getattr(orch, "enable_crypto", True)
        auto_entry_gold = getattr(orch, "enable_gold", True)

        # Lấy thông tin Crypto
        if orch.enable_crypto and hasattr(orch, "crypto_executor"):
            try:
                acc = await orch.crypto_executor.get_account_balance()
                crypto_equity = acc.get("equity", 10000.0)
                crypto_avail = acc.get("available_balance", 10000.0)
                binance_conn = True

                pos_list = await orch.crypto_executor.get_open_positions()
                total_notional = sum(abs(p.get("position_amt", 0.0)) * p.get("mark_price", 0.0) for p in pos_list)
                crypto_unrealized = sum(p.get("unrealized_profit", 0.0) for p in pos_list)
                if crypto_equity > 0:
                    crypto_leverage = round(total_notional / crypto_equity, 2)
            except Exception as e:
                logger.warning(f"[API] Lỗi lấy số dư Crypto: {e}")

        # Lấy thông tin MT5 Gold
        if orch.enable_gold and hasattr(orch, "gold_executor"):
            try:
                g_acc = orch.gold_executor.get_account_info()
                gold_balance = g_acc.get("balance", 5000.0)
                gold_equity = g_acc.get("equity", 5000.0)
                gold_free_margin = g_acc.get("margin_free", 5000.0)
                gold_unrealized = round(gold_equity - gold_balance, 2)
                mt5_conn = orch.gold_executor._connected
            except Exception as e:
                logger.warning(f"[API] Lỗi lấy số dư MT5: {e}")

        # Daily DD từ Risk Manager
        if hasattr(orch, "crypto_risk_manager"):
            try:
                rm = orch.crypto_risk_manager
                starting_eq = getattr(rm, "_daily_starting_equity", 10000.0)
                realized_pnl = getattr(rm, "_daily_realized_pnl", 0.0)
                dd = max(0.0, -realized_pnl / max(1.0, starting_eq))
                crypto_daily_dd = round(dd * 100.0, 2)
            except Exception as e:
                logger.warning(f"[API] Lỗi tính Daily Drawdown: {e}")

    total_equity = round(crypto_equity + gold_equity, 2)
    total_unrealized = round(crypto_unrealized + gold_unrealized, 2)

    # Tin tức ForexFactory
    upcoming_events = []
    is_blackout = False
    if orch and hasattr(orch, "news_filter"):
        try:
            now_utc = datetime.now(timezone.utc)
            is_blackout = await orch.news_filter.is_news_blackout(now_utc)
            # Lấy các sự kiện hôm nay và ngày mai
            for ev in orch.news_filter._events:
                if ev.date >= now_utc - timedelta(hours=1):
                    upcoming_events.append({
                        "title": ev.title,
                        "country": ev.country,
                        "date_str": ev.date.strftime("%Y-%m-%d %H:%M UTC"),
                        "impact": ev.impact,
                        "time_utc": ev.date.isoformat(),
                    })
            upcoming_events = upcoming_events[:8]
        except Exception as e:
            logger.warning(f"[API] Lỗi lấy lịch tin tức: {e}")

    # Đếm ngược nến 4H tiếp theo
    now_ts = int(datetime.now(timezone.utc).timestamp())
    sec_into_bar = now_ts % 14400
    sec_remaining = 14400 - sec_into_bar

    # Thống kê tổng hợp từ SQLite
    perf = await sqlite_store.get_performance_summary()

    return {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "total_equity": total_equity,
        "total_unrealized_pnl": total_unrealized,
        "crypto": {
            "equity": crypto_equity,
            "available_balance": crypto_avail,
            "unrealized_pnl": crypto_unrealized,
            "leverage": crypto_leverage,
            "max_leverage": getattr(settings, "max_portfolio_leverage", 3.5),
            "daily_drawdown_pct": crypto_daily_dd,
            "max_daily_drawdown_pct": getattr(settings, "daily_max_drawdown", 0.04) * 100.0,
            "connected": binance_conn,
            "auto_entry": auto_entry_crypto,
        },
        "gold": {
            "balance": gold_balance,
            "equity": gold_equity,
            "free_margin": gold_free_margin,
            "unrealized_pnl": gold_unrealized,
            "connected": mt5_conn,
            "auto_entry": auto_entry_gold,
        },
        "news": {
            "is_blackout": is_blackout,
            "upcoming_events": upcoming_events,
        },
        "next_bar_countdown_sec": sec_remaining,
        "performance": perf,
    }

@app.get("/api/positions")
async def get_positions():
    """Lấy danh sách các vị thế đang mở trên cả Binance và MT5 kèm trạng thái v3.6."""
    orch = get_orchestrator()
    results = []

    if not orch:
        return {"positions": results}

    # 1. Crypto Positions từ Binance
    if orch.enable_crypto and hasattr(orch, "crypto_executor"):
        try:
            pos_list = await orch.crypto_executor.get_open_positions()
            for p in pos_list:
                sym = p.get("symbol", "")
                side = p.get("side", "BUY")
                amt = abs(p.get("position_amt", 0.0))
                entry_p = float(p.get("entry_price", 0.0))
                mark_p = float(p.get("mark_price", entry_p))
                u_pnl = float(p.get("unrealized_profit", 0.0))

                # Lấy trạng thái v3.6
                t_state = orch.crypto_tracking_states.get(sym, {})
                initial_r = float(t_state.get("initial_r", entry_p * 0.02))
                r_mult = 0.0
                if initial_r > 0:
                    r_mult = (mark_p - entry_p) / initial_r if side == "BUY" else (entry_p - mark_p) / initial_r

                is_be = bool(t_state.get("is_breakeven_moved", False))
                is_pyr = bool(t_state.get("is_pyramided", False))
                next_lbl, next_px = compute_position_next_milestone(
                    market="CRYPTO",
                    side=side,
                    entry_price=entry_p,
                    initial_r=initial_r,
                    r_multiple=r_mult,
                    is_breakeven=is_be,
                    is_pyramided=is_pyr,
                    pyramid_level=1 if is_pyr else 0,
                )

                results.append({
                    "market": "CRYPTO",
                    "symbol": sym,
                    "side": side,
                    "size": amt,
                    "entry_price": entry_p,
                    "mark_price": mark_p,
                    "unrealized_pnl": round(u_pnl, 2),
                    "stop_loss": float(t_state.get("current_sl", t_state.get("initial_sl", 0.0))),
                    "r_multiple": round(r_mult, 2),
                    "is_breakeven": is_be,
                    "is_pyramided": is_pyr,
                    "chandelier_active": r_mult >= settings.chandelier_r_threshold,
                    "next_milestone_label": next_lbl,
                    "next_milestone_price": next_px,
                    "ticket": None,
                })
        except Exception as e:
            logger.error(f"[API] Lỗi lấy vị thế Crypto: {e}")

    # 2. MT5 Gold Positions
    if orch.enable_gold and hasattr(orch, "gold_executor"):
        try:
            g_pos_list = orch.gold_executor.get_open_positions()
            for gp in g_pos_list:
                ticket = gp.get("ticket")
                sym = gp.get("symbol", "XAUUSD")
                side = gp.get("type", "BUY")
                vol = float(gp.get("volume", 0.01))
                open_p = float(gp.get("price_open", 0.0))
                cur_p = float(gp.get("price_current", open_p))
                pnl = float(gp.get("profit", 0.0))

                t_state = orch.gold_tracking_states.get(ticket, {})
                initial_r = float(t_state.get("initial_r", 30.0))
                r_mult = 0.0
                if initial_r > 0:
                    r_mult = (cur_p - open_p) / initial_r if side == "BUY" else (open_p - cur_p) / initial_r

                comment = str(gp.get("comment", ""))
                pyr_level = 2 if "_PYR2" in comment else (1 if ("_PYR1" in comment or "_PYR" in comment) else 0)
                is_pyr = (pyr_level > 0) or bool(t_state.get("is_pyramided", False))
                is_be = bool(t_state.get("is_breakeven_moved", False))
                eff_pyr_level = max(pyr_level, 2 if t_state.get("pyramid_ticket_2") else (1 if is_pyr else 0))

                next_lbl, next_px = compute_position_next_milestone(
                    market="GOLD",
                    side=side,
                    entry_price=open_p,
                    initial_r=initial_r,
                    r_multiple=r_mult,
                    is_breakeven=is_be,
                    is_pyramided=is_pyr,
                    pyramid_level=eff_pyr_level,
                    gold_max_pyramids=settings.gold_max_pyramids,
                )

                results.append({
                    "market": "GOLD",
                    "symbol": sym,
                    "side": side,
                    "size": vol,
                    "entry_price": open_p,
                    "mark_price": cur_p,
                    "unrealized_pnl": round(pnl, 2),
                    "stop_loss": float(gp.get("sl", t_state.get("current_sl", 0.0))),
                    "r_multiple": round(r_mult, 2),
                    "is_breakeven": is_be,
                    "is_pyramided": is_pyr,
                    "pyramid_level": pyr_level,
                    "chandelier_active": r_mult >= settings.chandelier_r_threshold,
                    "next_milestone_label": next_lbl,
                    "next_milestone_price": next_px,
                    "ticket": ticket,
                })
        except Exception as e:
            logger.error(f"[API] Lỗi lấy vị thế MT5: {e}")

    return {"positions": results}


@app.get("/api/signal-radar")
async def get_signal_radar():
    """Trả về trạng thái độ sẵn sàng tín hiệu (Signal Radar) của toàn bộ 8 mã (7 Crypto + Vàng)."""
    orch = get_orchestrator()
    if not signal_radar_scanner.cached_items and orch and hasattr(orch, "_update_signal_radar_once"):
        await orch._update_signal_radar_once()
    return signal_radar_scanner.get_cached_payload()

@app.get("/api/trades")
async def get_trades(
    market: Optional[str] = Query(None),
    symbol: Optional[str] = Query(None),
    outcome: Optional[str] = Query(None),
    loss_category: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    """Truy vấn lịch sử lệnh đóng từ SQLite với bộ lọc chi tiết cho Alpha v3.7."""
    return await sqlite_store.get_closed_trades(
        market=market,
        symbol=symbol,
        outcome=outcome,
        loss_category=loss_category,
        search=search,
        limit=limit,
        offset=offset,
    )

@app.get("/api/trades/export.csv")
async def export_trades_csv():
    """Xuất toàn bộ lịch sử lệnh giao dịch thành file CSV để đối soát."""
    df = await sqlite_store.get_all_closed_trades_df()
    csv_str = df.to_csv(index=False)
    return Response(
        content=csv_str,
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=closed_trades_v37.csv"}
    )

@app.get("/api/analytics/loss-postmortem")
async def get_loss_postmortem_analytics():
    """Thống kê chuyên sâu Loss Post-Mortem và các đề xuất cải tiến tham số tự động."""
    return await sqlite_store.get_loss_postmortem_analytics()

@app.post("/api/trades/{trade_id}/note")
async def update_trade_lesson_note(
    trade_id: int,
    req: TradeNoteRequest,
    _auth: bool = Depends(verify_dashboard_pin)
):
    """Cập nhật ghi chú bài học kinh nghiệm (Lesson Note) cho lệnh giao dịch (Yêu cầu PIN)."""
    success = await sqlite_store.update_trade_lesson_note(trade_id, req.lesson_note)
    if not success:
        raise HTTPException(status_code=404, detail=f"Không tìm thấy Trade #{trade_id} để cập nhật ghi chú.")
    return {"success": True, "message": f"Đã lưu bài học kinh nghiệm cho Trade #{trade_id} thành công."}

@app.get("/api/equity-history")
async def get_equity_history(limit: int = Query(100, ge=10, le=500)):
    """Truy vấn snapshot lịch sử đường cong vốn từ SQLite."""
    history = await sqlite_store.get_equity_history(limit=limit)
    return {"history": history}

@app.get("/api/events")
async def get_events(limit: int = Query(50, ge=5, le=200)):
    """Truy vấn các sự kiện hệ thống gần nhất từ SQLite."""
    events = await sqlite_store.get_recent_events(limit=limit)
    return {"events": events}

# -------------------------------------------------------------
# Control Endpoints (Protected by X-Dashboard-Pin)
# -------------------------------------------------------------
@app.post("/api/control/toggle-market")
async def toggle_market(req: ToggleMarketRequest, _auth: bool = Depends(verify_dashboard_pin)):
    """Bật/tắt mở vị thế mới độc lập cho Crypto hoặc Vàng MT5."""
    orch = get_orchestrator()
    if not orch:
        raise HTTPException(status_code=503, detail="Hệ thống Paper Trading chưa sẵn sàng.")

    m = req.market.lower()
    if m == "crypto":
        orch.enable_crypto = req.enabled
        msg = f"{'BẬT' if req.enabled else 'TẮT'} nhận lệnh mới Crypto (Binance)"
    elif m in ("gold", "mt5"):
        orch.enable_gold = req.enabled
        msg = f"{'BẬT' if req.enabled else 'TẮT'} nhận lệnh mới Vàng (MT5)"
    else:
        raise HTTPException(status_code=400, detail=f"Thị trường không hợp lệ: {req.market}")

    logger.warning(f"🎛️ [CONTROL DESK] {msg}")
    await sqlite_store.record_system_event(
        level="WARNING",
        category="MANUAL_OVERRIDE",
        message=msg,
        symbol=req.market.upper(),
    )
    return {"success": True, "message": msg, "market": req.market, "enabled": req.enabled}

@app.post("/api/control/close-position")
async def close_position(req: ClosePositionRequest, _auth: bool = Depends(verify_dashboard_pin)):
    """Đóng khẩn cấp bằng tay 1 vị thế cụ thể trên sàn."""
    orch = get_orchestrator()
    if not orch:
        raise HTTPException(status_code=503, detail="Hệ thống Paper Trading chưa sẵn sàng.")

    m = req.market.upper()
    sym = req.symbol.upper()

    if m == "CRYPTO":
        res = await orch.crypto_executor.close_position_market(sym, reason="MANUAL_CLOSE_DESK")
        if res.get("success"):
            orch.crypto_tracking_states.pop(sym, None)
            await sqlite_store.record_system_event(
                level="INFO",
                category="MANUAL_CLOSE",
                message=f"Đóng vị thế Crypto {sym} bằng tay từ Control Desk.",
                symbol=sym,
            )
            await orch.crypto_reconciler.reconcile()
            return {"success": True, "message": f"Đã đóng vị thế {sym} thành công."}
        else:
            raise HTTPException(status_code=500, detail=f"Lỗi đóng vị thế Crypto: {res}")

    elif m == "GOLD":
        ticket = req.ticket
        if not ticket:
            open_pos = orch.gold_executor.get_open_positions()
            if open_pos:
                ticket = open_pos[0]["ticket"]
            else:
                return {"success": True, "message": "Không tìm thấy vị thế Vàng để đóng."}

        res = await orch.gold_executor.close_position(ticket)
        if res.get("success"):
            tracking_st = orch.gold_tracking_states.pop(ticket, {})
            for pyr_k in ("pyramid_ticket", "pyramid_ticket_1", "pyramid_ticket_2"):
                pyr_tick = tracking_st.get(pyr_k)
                if pyr_tick:
                    await orch.gold_executor.close_position(pyr_tick)

            await sqlite_store.record_system_event(
                level="INFO",
                category="MANUAL_CLOSE",
                message=f"Đóng vị thế Vàng Ticket {ticket} bằng tay từ Control Desk.",
                symbol="XAUUSD",
            )
            await orch.gold_reconciler.reconcile()
            return {"success": True, "message": f"Đã đóng vị thế Vàng Ticket {ticket}."}
        else:
            raise HTTPException(status_code=500, detail=f"Lỗi đóng vị thế MT5: {res}")

    else:
        raise HTTPException(status_code=400, detail=f"Market không hợp lệ: {m}")

@app.post("/api/control/kill-switch")
async def trigger_kill_switch(req: KillSwitchRequest, _auth: bool = Depends(verify_dashboard_pin)):
    """KÍCH HOẠT KILL-SWITCH: Đóng sạch toàn bộ vị thế, hủy mọi lệnh chờ và khóa hệ thống."""
    if req.confirmation.strip().upper() != "KILL":
        raise HTTPException(status_code=400, detail="Xác nhận không hợp lệ. Vui lòng nhập đúng chữ 'KILL'.")

    orch = get_orchestrator()
    if not orch:
        raise HTTPException(status_code=503, detail="Hệ thống Paper Trading chưa sẵn sàng.")

    logger.critical("🚨 [WEB CONTROL] KÍCH HOẠT KILL-SWITCH TOÀN HỆ THỐNG TỪ BẢNG ĐIỀU KHIỂN!")

    # 1. Tắt nhận lệnh mới
    orch.enable_crypto = False
    orch.enable_gold = False

    # 2. Quét sạch Binance
    crypto_res = await orch.crypto_executor.emergency_kill_switch_close_all()
    orch.crypto_tracking_states.clear()

    # 3. Quét sạch MT5
    gold_res = await orch.gold_executor.emergency_close_all_gold()
    orch.gold_tracking_states.clear()

    # 4. Ghi sự kiện vào SQLite & Gửi thông báo
    await sqlite_store.record_system_event(
        level="CRITICAL",
        category="KILL_SWITCH",
        message="Kill-Switch được kích hoạt từ Web Control Desk. Đã đóng toàn bộ vị thế và khóa mở lệnh.",
    )
    await orch.alert_bot.notify_kill_switch("Kích hoạt thủ công từ Web UI Control Center")

    return {
        "success": True,
        "message": "KILL-SWITCH ĐÃ THỰC THI THÀNH CÔNG! Toàn bộ vị thế đã được tất toán.",
        "crypto_result": crypto_res,
        "gold_result": gold_res,
    }

# -------------------------------------------------------------
# WebSocket Live Stream (2-Second Broadcast)
# -------------------------------------------------------------
@app.websocket("/ws/live")
async def websocket_live_stream(websocket: WebSocket):
    await websocket.accept()
    logger.info("[WS] Client kết nối WebSocket Live Dashboard.")
    try:
        while True:
            # 1. Lấy dữ liệu overview và positions
            overview_data = await get_overview()
            positions_data = await get_positions()

            # 2. Lấy logs gần nhất
            recent_logs = list(LOG_STREAM_BUFFER)[-25:]

            payload = {
                "type": "TICK_UPDATE",
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "overview": overview_data,
                "positions": positions_data.get("positions", []),
                "signal_radar": signal_radar_scanner.get_cached_payload(),
                "logs": recent_logs,
            }

            await websocket.send_json(payload)
            await asyncio.sleep(2.0)
    except WebSocketDisconnect:
        logger.info("[WS] Client ngắt kết nối WebSocket.")
    except Exception as e:
        logger.warning(f"[WS] Lỗi stream WebSocket: {e}")

# -------------------------------------------------------------
# Mount Static Build (React Dist)
# -------------------------------------------------------------
dist_path = Path("web/dist")
if dist_path.exists() and (dist_path / "index.html").exists():
    app.mount("/", StaticFiles(directory=str(dist_path), html=True), name="static_frontend")
    logger.info(f"[WEB UI] Đã mount thư mục static build tại {dist_path}")
