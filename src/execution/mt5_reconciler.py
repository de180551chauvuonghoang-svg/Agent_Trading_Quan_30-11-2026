from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Dict, List, Any, Optional
import MetaTrader5 as mt5

from src.core.logging import logger
from src.execution.mt5_executor import MT5Executor

@dataclass
class MT5ReconciliationReport:
    timestamp: datetime
    is_synced: bool
    orphan_positions: List[int] = field(default_factory=list)
    ghost_positions: List[int] = field(default_factory=list)
    missing_stop_losses: List[int] = field(default_factory=list)
    actions_taken: List[str] = field(default_factory=list)

    @property
    def issues(self) -> List[str]:
        return self.actions_taken

    def get(self, key: str, default: Any = None) -> Any:
        return getattr(self, key, default)

class MT5StateReconciler:
    """
    Hệ thống Đối soát trạng thái thực tế cho MT5 (MetaTrader 5 State Reconciler):
    - Coi MT5 Terminal là Single Source of Truth (SSOT).
    - Chu kỳ chạy 60s/lần và lúc Cold Start.
    - Phát hiện và tự động khắc phục:
      1. Missing SL: Vị thế trên sàn bị thiếu Stop Loss (sl == 0.0) -> Đặt SL bảo vệ khẩn cấp qua TRADE_ACTION_SLTP.
      2. Orphan Position: Vị thế có trên MT5 nhưng bot chưa ghi nhận -> Tự động nạp vào bộ nhớ.
      3. Ghost Position: Bot ghi nhận mở nhưng MT5 đã tự động chốt lời/cắt lỗ -> Dọn dẹp state và thông báo.
    """

    def __init__(
        self,
        executor: MT5Executor,
        local_positions: Optional[Dict[str, Dict[str, Any]]] = None,
    ):
        self.executor = executor
        self.local_positions: Dict[str, Dict[str, Any]] = local_positions if local_positions is not None else {}

    async def reconcile(self) -> MT5ReconciliationReport:
        now = datetime.now(timezone.utc)
        report = MT5ReconciliationReport(timestamp=now, is_synced=True)

        try:
            # 1. Lấy danh sách vị thế thực tế trên MT5 theo Magic Number
            mt5_positions = self.executor.get_open_positions()
            mt5_pos_map = {p["ticket"]: p for p in mt5_positions}

            # 2. Kiểm tra Orphan Position (Có trên MT5 nhưng local chưa có)
            for ticket, p in mt5_pos_map.items():
                sym = p["symbol"]
                comment = str(p.get("comment", ""))
                pyr_level = 2 if "_PYR2" in comment else (1 if ("_PYR1" in comment or "_PYR" in comment) else 0)
                pos_key = f"{sym}_PYR{pyr_level}" if pyr_level > 0 else sym

                if pos_key not in self.local_positions:
                    report.is_synced = False
                    report.orphan_positions.append(ticket)
                    action = f"[MT5 RECONCILER] Phát hiện Orphan Position {pos_key} (Ticket: {ticket}, {p['type']} {p['volume']} Lots). Đồng bộ vào local state."
                    logger.warning(action)
                    report.actions_taken.append(action)

                    self.local_positions[pos_key] = {
                        "ticket": ticket,
                        "symbol": sym,
                        "side": p["type"],
                        "entry_price": p["price_open"],
                        "lots": p["volume"],
                        "stop_loss": p["sl"],
                        "take_profit": p["tp"],
                        "comment": comment,
                        "is_pyramid": pyr_level > 0,
                        "pyramid_level": pyr_level,
                        "is_orphan": True,
                    }

            # 3. Kiểm tra Ghost Position (Local có nhưng MT5 đã đóng do chạm SL/TP)
            for pos_key in list(self.local_positions.keys()):
                local_p = self.local_positions[pos_key]
                local_ticket = local_p.get("ticket")
                if local_ticket and local_ticket not in mt5_pos_map:
                    report.is_synced = False
                    report.ghost_positions.append(local_ticket)
                    action = f"[MT5 RECONCILER] Phát hiện Ghost Position {pos_key} (Ticket: {local_ticket} đã tất toán trên MT5). Xóa khỏi local state."
                    logger.info(action)
                    report.actions_taken.append(action)
                    del self.local_positions[pos_key]

            # 4. Kiểm tra Missing Stop Loss cho các vị thế đang mở
            for ticket, p in mt5_pos_map.items():
                if p["sl"] <= 0.0:
                    report.is_synced = False
                    report.missing_stop_losses.append(ticket)
                    # Tính giá SL dự phòng: 2% từ giá vào lệnh
                    default_sl = (
                        round(p["price_open"] * 0.98, 2) if p["type"] == "BUY"
                        else round(p["price_open"] * 1.02, 2)
                    )
                    action = f"[MT5 RECONCILER] CẢNH BÁO: Vị thế {p['symbol']} (Ticket: {ticket}) KHÔNG CÓ STOP LOSS! Lập tức bổ sung SL tại ${default_sl:,.2f}..."
                    logger.critical(action)
                    report.actions_taken.append(action)

                    # Gửi yêu cầu TRADE_ACTION_SLTP để bổ sung SL
                    modify_req = {
                        "action": mt5.TRADE_ACTION_SLTP,
                        "position": ticket,
                        "symbol": p["symbol"],
                        "sl": default_sl,
                        "tp": p["tp"],
                    }
                    res = mt5.order_send(modify_req)
                    if res and res.retcode == mt5.TRADE_RETCODE_DONE:
                        logger.info(f"✅ Đã đặt lại Stop Loss khẩn cấp cho Ticket {ticket} thành công.")
                    else:
                        err = res.comment if res else str(mt5.last_error())
                        logger.error(f"❌ Không thể đặt SL cho Ticket {ticket}: {err}")

        except Exception as e:
            logger.error(f"Lỗi trong vòng lặp MT5 Reconciliation: {e}")
            report.is_synced = False
            report.actions_taken.append(f"MT5 Reconciliation error: {e}")

        return report
