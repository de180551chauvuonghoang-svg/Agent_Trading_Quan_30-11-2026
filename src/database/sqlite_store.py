import os
from pathlib import Path
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional
from contextlib import asynccontextmanager
import aiosqlite
import sqlite3

from src.config.settings import settings
from src.core.logging import logger

class SQLiteStore:
    """
    Cơ sở dữ liệu SQLite tối ưu hóa cao cho Quant Trading Desk Control Center:
    - Lưu trữ cục bộ tại data/trading_bot.db.
    - Cấu hình chống khóa file khi đọc/ghi đồng thời (Concurrent Anti-Lock):
      + PRAGMA journal_mode = WAL (Write-Ahead Logging)
      + PRAGMA synchronous = NORMAL
      + PRAGMA busy_timeout = 30000 (30 giây timeout)
    - 3 Bảng chuẩn hóa:
      1. closed_trades: Lịch sử mọi lệnh đóng (PnL, Phí, Swap, R-multiple, Pyramid)
      2. equity_snapshots: Đường cong vốn hợp nhất (ghi định kỳ mỗi 15 phút)
      3. system_events: Sự kiện hệ thống và tín hiệu v3.6 (Breakeven, Pyramid, Chandelier, v.v.)
    """

    def __init__(self, db_path: Optional[str] = None):
        self.db_path = db_path or settings.sqlite_db_path
        self._ensure_directory()

    def _ensure_directory(self) -> None:
        """Tự động tạo thư mục cha nếu chưa tồn tại."""
        p = Path(self.db_path)
        p.parent.mkdir(parents=True, exist_ok=True)

    @asynccontextmanager
    async def connect(self):
        """Mở kết nối aiosqlite an toàn qua context manager với WAL mode và timeout 30s."""
        self._ensure_directory()
        conn = await aiosqlite.connect(self.db_path, timeout=30.0)
        conn.row_factory = aiosqlite.Row
        await conn.execute("PRAGMA journal_mode=WAL;")
        await conn.execute("PRAGMA synchronous=NORMAL;")
        await conn.execute("PRAGMA busy_timeout=30000;")
        try:
            yield conn
        finally:
            await conn.close()

    async def initialize(self) -> None:
        """Khởi tạo cấu trúc bảng và chỉ mục tối ưu hóa truy vấn."""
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
        logger.info("[SQLITE STORE] Khởi tạo 3 bảng chuẩn hóa thành công.")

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
    ) -> int:
        """Ghi nhận một giao dịch đóng vào SQLite."""
        def _to_iso(t: Any) -> str:
            if isinstance(t, datetime):
                return t.isoformat()
            if isinstance(t, (int, float)):
                return datetime.fromtimestamp(t, tz=timezone.utc).isoformat()
            return str(t)

        async with self.connect() as conn:
            cursor = await conn.execute(
                """
                INSERT INTO closed_trades (
                    market, symbol, side, entry_time, exit_time,
                    entry_price, exit_price, size, gross_pnl, fee_or_spread,
                    funding_or_swap, net_pnl, r_multiple, is_pyramid, exit_reason
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                )
            )
            await conn.commit()
            return cursor.lastrowid or 0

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
        """Ghi nhận sự kiện hệ thống (Breakeven, Pyramid, Chandelier, Circuit Breaker, Kill-Switch...)."""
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
        limit: int = 50,
        offset: int = 0,
    ) -> Dict[str, Any]:
        """Truy vấn danh sách lệnh đóng có phân trang và bộ lọc."""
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
                    COALESCE(SUM(CASE WHEN is_pyramid = 1 THEN 1 ELSE 0 END), 0) as pyramid_trades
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
