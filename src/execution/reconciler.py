from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Dict, List, Any, Optional
import httpx
from src.core.logging import logger
from src.execution.binance_executor import BinanceFuturesExecutor

@dataclass
class ReconciliationReport:
    timestamp: datetime
    is_synced: bool
    orphan_positions: List[str] = field(default_factory=list)
    ghost_positions: List[str] = field(default_factory=list)
    missing_stop_losses: List[str] = field(default_factory=list)
    actions_taken: List[str] = field(default_factory=list)

    @property
    def missing_sl(self) -> List[str]:
        return self.missing_stop_losses

    @property
    def issues(self) -> List[str]:
        return self.actions_taken

    def __getitem__(self, item: str) -> Any:
        if item == "missing_sl":
            return self.missing_stop_losses
        if item == "issues":
            return self.actions_taken
        return getattr(self, item)

    def get(self, item: str, default: Any = None) -> Any:
        try:
            return self[item]
        except (AttributeError, KeyError):
            return default

class StateReconciler:
    """
    Hệ thống Đối soát trạng thái thực tế (State Reconciliation Loop):
    - Coi Binance Futures là Single Source of Truth (SSOT).
    - Chạy khi Cold Start và chu kỳ 60s/lần.
    - Phát hiện và tự động khắc phục:
      1. Orphan Position: Vị thế trên sàn có nhưng bot không ghi nhận -> Bổ sung vào state và đặt SL.
      2. Ghost Position: Bot ghi nhận mở nhưng sàn đã đóng/chạm SL -> Cập nhật đóng và xóa lệnh chờ thừa.
      3. Missing SL: Vị thế đang mở nhưng lệnh Stop Loss bị mất/hủy -> Đặt lại SL khẩn cấp.
    """
    def __init__(
        self,
        executor: BinanceFuturesExecutor,
        symbols: Optional[List[str]] = None,
        local_positions: Optional[Dict[str, Dict[str, Any]]] = None
    ):
        self.executor = executor
        self.symbols = [s.upper() for s in symbols] if symbols else []
        self.local_positions: Dict[str, Dict[str, Any]] = local_positions if local_positions is not None else {}

    async def reconcile(
        self,
        local_positions: Optional[Dict[str, Dict[str, Any]]] = None,
        client: Optional[httpx.AsyncClient] = None
    ) -> ReconciliationReport:
        now = datetime.now(timezone.utc)
        report = ReconciliationReport(timestamp=now, is_synced=True)

        # Nếu không truyền vào thì dùng self.local_positions nội bộ
        target_local = self.local_positions if local_positions is None else local_positions

        try:
            # 1. Lấy dữ liệu thực tế từ sàn
            exchange_positions = await self.executor.get_open_positions(client=client)
            exchange_orders = await self.executor.get_open_orders(client=client)

            if isinstance(exchange_positions, dict):
                exchange_pos_map = exchange_positions
            else:
                exchange_pos_map = {p["symbol"]: p for p in exchange_positions}

            # Lọc các lệnh STOP_MARKET đang chờ
            stop_orders_map = {}
            for o in exchange_orders:
                if o.get("type") in ("STOP_MARKET", "STOP"):
                    stop_orders_map[o.get("symbol")] = o

            # 2. Kiểm tra Orphan Position (Có trên sàn nhưng không có trong bot)
            for sym, ex_pos in exchange_pos_map.items():
                if sym not in target_local:
                    report.is_synced = False
                    report.orphan_positions.append(sym)
                    amt = abs(ex_pos.get("position_amt", ex_pos.get("units", 0.0)))
                    action = f"Phát hiện Orphan Position {sym} ({ex_pos['side']} {amt}). Tự động đồng bộ vào local state."
                    logger.critical(f"🚨 [RECONCILER] {action}")
                    report.actions_taken.append(action)

                    # Tự động nạp vào local_positions
                    target_local[sym] = {
                        "symbol": sym,
                        "side": ex_pos["side"],
                        "entry_price": ex_pos["entry_price"],
                        "units": amt,
                        "entry_fee": 0.0,
                        "accumulated_funding": 0.0,
                        "stop_loss_price": ex_pos["entry_price"] * (0.97 if ex_pos["side"] == "BUY" else 1.03),
                        "take_profit_price": 0.0,
                        "is_orphan": True
                    }

            # 3. Kiểm tra Ghost Position (Bot ghi nhận mở nhưng trên sàn đã tất toán)
            for sym in list(target_local.keys()):
                if sym not in exchange_pos_map:
                    report.is_synced = False
                    report.ghost_positions.append(sym)
                    action = f"Phát hiện Ghost Position {sym} (đã đóng trên sàn). Xóa khỏi local state và dọn dẹp lệnh chờ."
                    logger.warning(f"⚠️ [RECONCILER] {action}")
                    report.actions_taken.append(action)

                    # Hủy lệnh Stop Loss mồ côi nếu còn
                    if client:
                        await self.executor.cancel_all_orders_for_symbol(sym, client=client)
                    else:
                        await self.executor.cancel_all_orders_for_symbol(sym)
                    del target_local[sym]

            # 4. Kiểm tra Missing Stop Loss cho các vị thế đang mở
            for sym, ex_pos in exchange_pos_map.items():
                if sym not in stop_orders_map:
                    report.is_synced = False
                    report.missing_stop_losses.append(sym)
                    # Lấy giá SL đã tính toán
                    local_info = target_local.get(sym, {})
                    sl_price = local_info.get("stop_loss_price")
                    if not sl_price or sl_price <= 0:
                        sl_price = ex_pos["entry_price"] * (0.97 if ex_pos["side"] == "BUY" else 1.03)

                    action = f"Vị thế {sym} bị thiếu Stop Loss bảo vệ trên sàn! Lập tức đặt Stop Loss khẩn cấp tại {sl_price}."
                    logger.critical(f"🛡️ [RECONCILER] {action}")
                    report.actions_taken.append(action)

                    try:
                        await self.executor.place_stop_loss_market(
                            symbol=sym,
                            side=ex_pos["side"],
                            stop_price=sl_price,
                            client=client
                        )
                    except Exception as sl_err:
                        logger.error(f"Lỗi khi đặt lại SL cho {sym}: {sl_err}")

        except Exception as e:
            logger.error(f"Lỗi trong chu kỳ Reconciliation: {e}")
            report.is_synced = False
            report.actions_taken.append(f"Reconciliation error: {e}")

        return report
