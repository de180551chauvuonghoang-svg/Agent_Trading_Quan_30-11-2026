import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional, Dict, Any, Tuple
import aiosqlite
import pandas as pd
from src.core.logging import logger

def classify_losing_trade(
    net_pnl: float,
    gross_pnl: float,
    mfe_r: float,
    holding_bars: int,
    pyramid_level: int,
) -> Optional[str]:
    """
    Bộ chẩn đoán nguyên nhân lệnh thua tự động (Loss Post-Mortem Classifier):
    1. FALSE_BREAKOUT_WHIPSAW: Cắt lỗ nhanh trong <= 3 nến 4H và mfe_r < 0.5.
    2. PROFIT_GIVEBACK_PRE_BE: Giá từng chạy đúng hướng đạt mfe_r >= 1.0 nhưng quay đầu cắn SL trước khi chạm ngưỡng Breakeven +1.5R.
    3. PYRAMID_PULLBACK_STOP: Lệnh nhồi (pyramid_level >= 1) bị quét SL do nhịp điều chỉnh.
    4. TREND_EXHAUSTION_CHOP: Giữ lệnh kéo dài (> 10 nến 4H) trong vùng giằng co rồi mới chạm SL.
    5. FEE_SWAP_DRAG: Lãi gộp (gross_pnl >= 0) nhưng thành lỗ ròng do phí sàn, funding hoặc swap qua đêm.
    """
    if net_pnl >= 0:
        return None

    # Nhóm 5: Fee & Swap Drag
    if gross_pnl >= 0 and net_pnl < 0:
        return "FEE_SWAP_DRAG"

    # Nhóm 3: Pyramid Pullback Stop
    if pyramid_level >= 1:
        return "PYRAMID_PULLBACK_STOP"

    # Nhóm 2: Lãi từng >= +1.0R nhưng bị tuột trước khi chạm +1.5R
    if mfe_r >= 1.0:
        return "PROFIT_GIVEBACK_PRE_BE"

    # Nhóm 1: False Breakout Whipsaw (<= 3 nến và mfe_r < 0.5)
    if holding_bars <= 3 and mfe_r < 0.5:
        return "FALSE_BREAKOUT_WHIPSAW"

    # Nhóm 4: Trend Exhaustion Chop (giữ > 10 nến giằng co)
    if holding_bars > 10:
        return "TREND_EXHAUSTION_CHOP"

    return "OTHER_LOSS"


class SQLiteStore:
    """
    Cơ sở dữ liệu SQLite quản lý giao dịch, snapshot vốn và nhật ký hệ thống:
    - Bật PRAGMA journal_mode=WAL; cho phép đọc/ghi đồng thời không khóa file.
    - PRAGMA synchronous=NORMAL; tăng tốc độ I/O và busy_timeout=30.0s chống xung đột.
    - Hỗ trợ Schema Migration tự động an toàn cho Alpha v3.7 (Loss Post-Mortem & Multi-Stage Pyramids).
    """

    def __init__(self, db_path: str = "data/trading_bot.db"):
        self.db_path = Path(db_path)

    def _ensure_directory(self):
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

    @asynccontextmanager
    async def connect(self):
        """Async context manager quản lý kết nối SQLite an toàn với WAL mode."""
        self._ensure_directory()
        conn = await aiosqlite.connect(self.db_path, timeout=30.0)
        conn.row_factory = aiosqlite.Row
        try:
            await conn.execute("PRAGMA journal_mode=WAL;")
            await conn.execute("PRAGMA synchronous=NORMAL;")
            await conn.execute("PRAGMA busy_timeout=30000;")
            yield conn
        finally:
            await conn.close()

    async def initialize(self):
        """Khởi tạo cấu trúc bảng, chỉ mục và tự động migrate các cột Alpha v3.7."""
        self._ensure_directory()
        logger.info(f"[SQLITE STORE] Khởi tạo cơ sở dữ liệu tại {self.db_path} (WAL Mode)...")

        async with self.connect() as conn:
            # 1. Bảng closed_trades
            await conn.execute("""
                CREATE TABLE IF NOT EXISTS closed_trades (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    market TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    side TEXT NOT NULL,
                    entry_time TIMESTAMP NOT NULL,
                    exit_time TIMESTAMP NOT NULL,
                    entry_price REAL NOT NULL,
                    exit_price REAL NOT NULL,
                    size REAL NOT NULL,
                    gross_pnl REAL NOT NULL,
                    fee_or_spread REAL NOT NULL,
                    funding_or_swap REAL NOT NULL,
                    net_pnl REAL NOT NULL,
                    r_multiple REAL NOT NULL,
                    is_pyramid INTEGER NOT NULL DEFAULT 0,
                    exit_reason TEXT NOT NULL
                );
            """)
            await conn.execute("CREATE INDEX IF NOT EXISTS idx_trades_symbol ON closed_trades(symbol);")
            await conn.execute("CREATE INDEX IF NOT EXISTS idx_trades_exit_time ON closed_trades(exit_time);")

            # MIGRATION AN TOÀN CHO ALPHA V3.7
            cursor = await conn.execute("PRAGMA table_info(closed_trades);")
            rows = await cursor.fetchall()
            existing_cols = {row["name"] for row in rows}

            v37_columns = [
                ("pyramid_level", "INTEGER NOT NULL DEFAULT 0"),
                ("adx_at_entry", "REAL"),
                ("holding_bars", "INTEGER DEFAULT 1"),
                ("mfe_r", "REAL DEFAULT 0.0"),
                ("mae_r", "REAL DEFAULT 0.0"),
                ("loss_category", "TEXT"),
                ("lesson_note", "TEXT"),
                ("gate_mask", "INTEGER DEFAULT 0"),
            ]
            for col_name, col_def in v37_columns:
                if col_name not in existing_cols:
                    await conn.execute(f"ALTER TABLE closed_trades ADD COLUMN {col_name} {col_def};")
                    logger.info(f"[SQLITE STORE] Đã migrate thêm cột '{col_name}' vào closed_trades.")

            # 2. Bảng equity_snapshots
            await conn.execute("""
                CREATE TABLE IF NOT EXISTS equity_snapshots (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TIMESTAMP NOT NULL,
                    total_equity REAL NOT NULL,
                    crypto_equity REAL NOT NULL,
                    gold_equity REAL NOT NULL,
                    unrealized_pnl REAL NOT NULL DEFAULT 0.0,
                    open_positions_count INTEGER NOT NULL DEFAULT 0
                );
            """)
            await conn.execute("CREATE INDEX IF NOT EXISTS idx_equity_timestamp ON equity_snapshots(timestamp);")

            # 3. Bảng system_events
            await conn.execute("""
                CREATE TABLE IF NOT EXISTS system_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TIMESTAMP NOT NULL,
                    level TEXT NOT NULL,
                    category TEXT NOT NULL,
                    symbol TEXT,
                    message TEXT NOT NULL
                );
            """)
            await conn.execute("CREATE INDEX IF NOT EXISTS idx_events_timestamp ON system_events(timestamp);")

            await conn.commit()
        logger.info("[SQLITE STORE] Khởi tạo & Migration cơ sở dữ liệu thành công.")

    async def record_closed_trade(
        self,
        market: str,
        symbol: str,
        side: str,
        entry_time: Any,
        exit_time: Any,
        entry_price: float,
        exit_price: float,
        size: float,
        gross_pnl: float,
        fee_or_spread: float,
        funding_or_swap: float,
        net_pnl: float,
        r_multiple: float,
        is_pyramid: bool,
        exit_reason: str,
        pyramid_level: int = 0,
        adx_at_entry: Optional[float] = None,
        holding_bars: int = 1,
        mfe_r: float = 0.0,
        mae_r: float = 0.0,
        loss_category: Optional[str] = None,
        lesson_note: Optional[str] = None,
        gate_mask: int = 0,
    ) -> int:
        """Ghi nhận một giao dịch đóng vào SQLite kèm phân loại lệnh thua tự động."""
        def _to_iso(t: Any) -> str:
            if isinstance(t, datetime):
                return t.isoformat()
            if isinstance(t, (int, float)):
                return datetime.fromtimestamp(t, tz=timezone.utc).isoformat()
            return str(t)

        # Tự động chẩn đoán nhóm lỗi nếu là lệnh thua
        if net_pnl < 0 and not loss_category:
            loss_category = classify_losing_trade(
                net_pnl=net_pnl,
                gross_pnl=gross_pnl,
                mfe_r=mfe_r,
                holding_bars=holding_bars,
                pyramid_level=pyramid_level or (1 if is_pyramid else 0),
            )

        actual_pyr_level = pyramid_level if pyramid_level > 0 else (1 if is_pyramid else 0)

        async with self.connect() as conn:
            cursor = await conn.execute(
                """
                INSERT INTO closed_trades (
                    market, symbol, side, entry_time, exit_time,
                    entry_price, exit_price, size, gross_pnl, fee_or_spread,
                    funding_or_swap, net_pnl, r_multiple, is_pyramid, exit_reason,
                    pyramid_level, adx_at_entry, holding_bars, mfe_r, mae_r,
                    loss_category, lesson_note, gate_mask
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    market.upper(),
                    symbol.upper(),
                    side.upper(),
                    _to_iso(entry_time),
                    _to_iso(exit_time),
                    float(entry_price),
                    float(exit_price),
                    float(size),
                    float(gross_pnl),
                    float(fee_or_spread),
                    float(funding_or_swap),
                    float(net_pnl),
                    float(r_multiple),
                    1 if is_pyramid else 0,
                    str(exit_reason),
                    int(actual_pyr_level),
                    float(adx_at_entry) if adx_at_entry is not None else None,
                    int(holding_bars),
                    float(mfe_r),
                    float(mae_r),
                    loss_category,
                    lesson_note,
                    int(gate_mask),
                )
            )
            await conn.commit()
            return cursor.lastrowid or 0

    async def update_trade_lesson_note(self, trade_id: int, lesson_note: str) -> bool:
        """Cập nhật ghi chú bài học kinh nghiệm (Loss Post-Mortem Note) cho một lệnh."""
        async with self.connect() as conn:
            cursor = await conn.execute(
                "UPDATE closed_trades SET lesson_note = ? WHERE id = ?",
                (lesson_note.strip(), trade_id)
            )
            await conn.commit()
            return cursor.rowcount > 0

    async def record_equity_snapshot(
        self,
        total_equity: float,
        crypto_equity: float,
        gold_equity: float,
        unrealized_pnl: float = 0.0,
        open_positions_count: int = 0,
        timestamp: Optional[datetime] = None,
    ) -> int:
        """Ghi nhận snapshot đường cong vốn định kỳ."""
        ts = timestamp or datetime.now(timezone.utc)
        iso_ts = ts.isoformat()

        async with self.connect() as conn:
            cursor = await conn.execute(
                """
                INSERT INTO equity_snapshots (
                    timestamp, total_equity, crypto_equity, gold_equity,
                    unrealized_pnl, open_positions_count
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    iso_ts,
                    float(total_equity),
                    float(crypto_equity),
                    float(gold_equity),
                    float(unrealized_pnl),
                    int(open_positions_count),
                )
            )
            await conn.commit()
            return cursor.lastrowid or 0

    async def record_system_event(
        self,
        level: str,
        category: str,
        message: str,
        symbol: Optional[str] = None,
        timestamp: Optional[datetime] = None,
    ) -> int:
        """Ghi nhận sự kiện hệ thống."""
        ts = timestamp or datetime.now(timezone.utc)
        iso_ts = ts.isoformat()

        async with self.connect() as conn:
            cursor = await conn.execute(
                """
                INSERT INTO system_events (
                    timestamp, level, category, symbol, message
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (
                    iso_ts,
                    level.upper(),
                    category.upper(),
                    symbol.upper() if symbol else None,
                    message,
                )
            )
            await conn.commit()
            return cursor.lastrowid or 0

    async def get_closed_trades(
        self,
        market: Optional[str] = None,
        symbol: Optional[str] = None,
        outcome: Optional[str] = None, # 'win', 'loss', 'pyramid'
        loss_category: Optional[str] = None,
        search: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> Dict[str, Any]:
        """Truy vấn danh sách lệnh đóng có phân trang và bộ lọc chuyên sâu."""
        query = "SELECT * FROM closed_trades WHERE 1=1"
        count_query = "SELECT COUNT(*) as cnt FROM closed_trades WHERE 1=1"
        params: List[Any] = []

        if market:
            query += " AND market = ?"
            count_query += " AND market = ?"
            params.append(market.upper())
        if symbol:
            query += " AND symbol = ?"
            count_query += " AND symbol = ?"
            params.append(symbol.upper())
        if outcome:
            out = outcome.lower()
            if out == "win":
                query += " AND net_pnl > 0"
                count_query += " AND net_pnl > 0"
            elif out == "loss":
                query += " AND net_pnl <= 0"
                count_query += " AND net_pnl <= 0"
            elif out == "pyramid":
                query += " AND (is_pyramid = 1 OR pyramid_level > 0)"
                count_query += " AND (is_pyramid = 1 OR pyramid_level > 0)"
        if loss_category:
            query += " AND loss_category = ?"
            count_query += " AND loss_category = ?"
            params.append(loss_category.upper())
        if search:
            s_param = f"%{search.strip()}%"
            query += " AND (symbol LIKE ? OR exit_reason LIKE ? OR lesson_note LIKE ?)"
            count_query += " AND (symbol LIKE ? OR exit_reason LIKE ? OR lesson_note LIKE ?)"
            params.extend([s_param, s_param, s_param])

        query += " ORDER BY exit_time DESC LIMIT ? OFFSET ?"
        exec_params = list(params) + [limit, offset]

        async with self.connect() as conn:
            count_cursor = await conn.execute(count_query, params)
            count_row = await count_cursor.fetchone()
            total_count = count_row["cnt"] if count_row else 0

            cursor = await conn.execute(query, exec_params)
            rows = await cursor.fetchall()
            trades = [dict(r) for r in rows]

        return {
            "total": total_count,
            "limit": limit,
            "offset": offset,
            "trades": trades,
        }

    async def get_loss_postmortem_analytics(self) -> Dict[str, Any]:
        """Thống kê tổng hợp Loss Post-Mortem phục vụ phân tích lệnh thua và gợi ý cải tiến."""
        async with self.connect() as conn:
            # 1. Tổng quát lệnh thua
            cursor = await conn.execute("""
                SELECT
                    COUNT(*) as total_losing_trades,
                    COALESCE(ABS(SUM(net_pnl)), 0.0) as total_loss_amount,
                    COALESCE(AVG(ABS(net_pnl)), 0.0) as avg_loss_amount,
                    COALESCE(AVG(holding_bars), 0.0) as avg_holding_bars,
                    COALESCE(SUM(CASE WHEN mfe_r >= 1.0 THEN 1 ELSE 0 END), 0) as mfe_gte_1r_count,
                    COALESCE(SUM(CASE WHEN is_pyramid = 1 OR pyramid_level > 0 THEN 1 ELSE 0 END), 0) as pyramid_loss_count
                FROM closed_trades
                WHERE net_pnl < 0
            """)
            summary_row = await cursor.fetchone()
            total_losses = summary_row["total_losing_trades"] if summary_row else 0

            # Giám sát Thống kê Sống: Wald SPRT & KL-Divergence (Alpha v3.9)
            r_cursor = await conn.execute("SELECT r_multiple FROM closed_trades ORDER BY exit_time ASC")
            all_r = [float(row["r_multiple"]) for row in await r_cursor.fetchall()]
            from src.backtest.statistical_audit import compute_wald_sprt, compute_kl_divergence
            wald_sprt = compute_wald_sprt(all_r)
            if len(all_r) >= 20:
                mid = len(all_r) // 2
                kl_drift = compute_kl_divergence(all_r[:mid], all_r[mid:])
            else:
                kl_drift = {"kl_divergence": 0.0, "drift_status": "INSUFFICIENT_DATA", "is_drifted": False}

            if total_losses == 0:
                return {
                    "total_losing_trades": 0,
                    "total_loss_amount": 0.0,
                    "avg_loss_amount": 0.0,
                    "avg_holding_bars": 0.0,
                    "mfe_gte_1r_pct": 0.0,
                    "pyramid_loss_pct": 0.0,
                    "category_breakdown": [],
                    "top_losing_symbols": [],
                    "recent_lessons": [],
                    "recommendations": ["Chưa có dữ liệu lệnh thua nào được ghi nhận."],
                    "wald_sprt": wald_sprt,
                    "kl_drift": kl_drift,
                }

            # 2. Phân bổ theo Loss Category
            cat_cursor = await conn.execute("""
                SELECT
                    COALESCE(loss_category, 'OTHER_LOSS') as category,
                    COUNT(*) as count,
                    COALESCE(ABS(SUM(net_pnl)), 0.0) as total_loss
                FROM closed_trades
                WHERE net_pnl < 0
                GROUP BY COALESCE(loss_category, 'OTHER_LOSS')
                ORDER BY count DESC
            """)
            cat_rows = await cat_cursor.fetchall()
            category_breakdown = [
                {
                    "category": r["category"],
                    "count": r["count"],
                    "pct": round((r["count"] / total_losses) * 100.0, 1),
                    "total_loss": round(r["total_loss"], 2),
                }
                for r in cat_rows
            ]

            # 3. Top Symbol thua nhiều nhất
            sym_cursor = await conn.execute("""
                SELECT
                    symbol,
                    COUNT(*) as loss_count,
                    COALESCE(ABS(SUM(net_pnl)), 0.0) as total_loss
                FROM closed_trades
                WHERE net_pnl < 0
                GROUP BY symbol
                ORDER BY total_loss DESC
                LIMIT 5
            """)
            sym_rows = await sym_cursor.fetchall()
            top_losing_symbols = [
                {
                    "symbol": r["symbol"],
                    "loss_count": r["loss_count"],
                    "total_loss": round(r["total_loss"], 2),
                }
                for r in sym_rows
            ]

            # 4. Danh sách các lệnh có ghi chú bài học gần nhất
            lesson_cursor = await conn.execute("""
                SELECT id, symbol, side, exit_time, net_pnl, loss_category, lesson_note
                FROM closed_trades
                WHERE lesson_note IS NOT NULL AND TRIM(lesson_note) != ''
                ORDER BY exit_time DESC
                LIMIT 8
            """)
            lesson_rows = await lesson_cursor.fetchall()
            recent_lessons = [dict(r) for r in lesson_rows]

            mfe_gte_1r_count = summary_row["mfe_gte_1r_count"]
            mfe_gte_1r_pct = round((mfe_gte_1r_count / total_losses) * 100.0, 1)
            pyr_loss_count = summary_row["pyramid_loss_count"]
            pyr_loss_pct = round((pyr_loss_count / total_losses) * 100.0, 1)

            # 5. Đề xuất cải tiến tự động (Actionable Quantitative Recommendations)
            recommendations: List[str] = []
            if mfe_gte_1r_pct >= 20.0:
                recommendations.append(
                    f"Có {mfe_gte_1r_pct}% lệnh thua từng đạt MFE >= +1.0R nhưng bị tuột lãi trước khi tới Breakeven +1.5R. Cân nhắc thử nghiệm hạ mốc kích hoạt Breakeven xuống +1.0R hoặc +1.2R."
                )

            whipsaw = next((c for c in category_breakdown if c["category"] == "FALSE_BREAKOUT_WHIPSAW"), None)
            if whipsaw and whipsaw["pct"] >= 35.0:
                recommendations.append(
                    f"Tỷ lệ False Breakout Whipsaw chiếm {whipsaw['pct']}% lệnh thua. Cân nhắc nâng ngưỡng lọc Trend Regime ADX từ 20.0 lên 22.0 để tránh bẫy sideway giả."
                )

            fee_drag = next((c for c in category_breakdown if c["category"] == "FEE_SWAP_DRAG"), None)
            if fee_drag and fee_drag["pct"] >= 15.0:
                recommendations.append(
                    f"Có {fee_drag['pct']}% lệnh chịu áp lực bào mòn vốn từ Phí và Swap đêm. Kiểm tra tần suất giao dịch và hạn chế giữ lệnh Vàng qua đêm thứ Tư (Triple Swap)."
                )

            if not recommendations:
                recommendations.append(
                    "Tỷ lệ phân bổ nguyên nhân thua lỗ cân bằng và nằm trong biên độ kiểm soát của quy tắc quản trị vốn Fixed Fractional."
                )

            return {
                "total_losing_trades": total_losses,
                "total_loss_amount": round(summary_row["total_loss_amount"], 2),
                "avg_loss_amount": round(summary_row["avg_loss_amount"], 2),
                "avg_holding_bars": round(summary_row["avg_holding_bars"], 1),
                "mfe_gte_1r_pct": mfe_gte_1r_pct,
                "pyramid_loss_pct": pyr_loss_pct,
                "category_breakdown": category_breakdown,
                "top_losing_symbols": top_losing_symbols,
                "recent_lessons": recent_lessons,
                "recommendations": recommendations,
                "wald_sprt": wald_sprt,
                "kl_drift": kl_drift,
            }

    async def get_all_closed_trades_df(self) -> pd.DataFrame:
        """Lấy toàn bộ lịch sử lệnh để xuất CSV."""
        async with self.connect() as conn:
            cursor = await conn.execute("SELECT * FROM closed_trades ORDER BY exit_time DESC")
            rows = await cursor.fetchall()
            if not rows:
                return pd.DataFrame()
            return pd.DataFrame([dict(r) for r in rows])

    async def get_equity_history(self, limit: int = 200) -> List[Dict[str, Any]]:
        """Truy vấn lịch sử snapshot vốn để vẽ biểu đồ Equity Curve."""
        async with self.connect() as conn:
            cursor = await conn.execute(
                """
                SELECT * FROM equity_snapshots
                ORDER BY timestamp ASC
                LIMIT ?
                """,
                (limit,)
            )
            rows = await cursor.fetchall()
            return [dict(r) for r in rows]

    async def get_recent_events(self, limit: int = 50) -> List[Dict[str, Any]]:
        """Truy vấn các sự kiện hệ thống mới nhất."""
        async with self.connect() as conn:
            cursor = await conn.execute(
                """
                SELECT * FROM system_events
                ORDER BY timestamp DESC
                LIMIT ?
                """,
                (limit,)
            )
            rows = await cursor.fetchall()
            return [dict(r) for r in rows]

    async def get_performance_summary(self) -> Dict[str, Any]:
        """Tính toán nhanh số liệu thống kê từ lịch sử lệnh đóng."""
        async with self.connect() as conn:
            cursor = await conn.execute("""
                SELECT
                    COUNT(*) as total_trades,
                    SUM(CASE WHEN net_pnl > 0 THEN 1 ELSE 0 END) as win_trades,
                    SUM(CASE WHEN net_pnl <= 0 THEN 1 ELSE 0 END) as loss_trades,
                    COALESCE(SUM(net_pnl), 0.0) as total_net_pnl,
                    COALESCE(SUM(CASE WHEN net_pnl > 0 THEN net_pnl ELSE 0 END), 0.0) as gross_profit,
                    COALESCE(ABS(SUM(CASE WHEN net_pnl < 0 THEN net_pnl ELSE 0 END)), 0.0) as gross_loss,
                    COALESCE(SUM(CASE WHEN is_pyramid = 1 OR pyramid_level > 0 THEN 1 ELSE 0 END), 0) as pyramid_trades
                FROM closed_trades
            """)
            row = await cursor.fetchone()
            if not row or row["total_trades"] == 0:
                return {
                    "total_trades": 0,
                    "win_rate": 0.0,
                    "total_net_pnl": 0.0,
                    "profit_factor": 0.0,
                    "pyramid_trades": 0,
                }

            total = row["total_trades"]
            wins = row["win_trades"]
            win_rate = (wins / total) * 100.0 if total > 0 else 0.0
            gross_p = row["gross_profit"]
            gross_l = row["gross_loss"]
            pf = (gross_p / gross_l) if gross_l > 0 else (99.0 if gross_p > 0 else 1.0)

            return {
                "total_trades": total,
                "win_rate": round(win_rate, 2),
                "total_net_pnl": round(row["total_net_pnl"], 2),
                "profit_factor": round(pf, 2),
                "pyramid_trades": row["pyramid_trades"],
            }

sqlite_store = SQLiteStore()
