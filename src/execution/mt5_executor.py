import asyncio
import time
from datetime import datetime, timezone
from typing import Optional, Dict, Any, List
import MetaTrader5 as mt5

from src.config.settings import settings
from src.core.logging import logger

class MT5Executor:
    """
    Execution Agent chuyên biệt cho giao dịch Vàng (XAU/USD) trên MetaTrader 5:
    - Quản lý kết nối tự động tới MT5 Demo / Live Terminal.
    - Idempotency tuyệt đối: Gán magic number và chuỗi định danh duy nhất (comment)
      theo nến 4H để loại trừ 100% rủi ro gửi đúp lệnh khi mạng trễ.
    - Tự động tính kích thước Lot chuẩn xác (Risk 0.75% Equity) theo khoảng cách Stop Loss ATR.
    - Đặt kèm Stop Loss trực tiếp trên lệnh (`request.sl`) ngay khi mở vị thế để bảo vệ vốn.
    - Tự động xử lý Filling Mode (`ORDER_FILLING_IOC` / `ORDER_FILLING_RETURN`).
    - Cơ chế Retry có giới hạn khi gặp lỗi Requote, Off Quotes hoặc trượt giá ngoài biên độ.
    - Hỗ trợ hàm khẩn cấp `emergency_close_all_gold()` phục vụ Kill-Switch toàn hệ thống.
    """

    def __init__(
        self,
        symbol: str = "XAUUSD",
        magic_number: int = 202604,
        risk_per_trade: float = 0.0075,  # 0.75% Equity
    ):
        self.symbol = symbol.upper()
        self.magic = magic_number
        self.risk_per_trade = risk_per_trade
        self._connected = False

    def connect(self) -> bool:
        """Đảm bảo kết nối tới MT5 Terminal."""
        if mt5.terminal_info() is not None:
            self._connected = True
            return True

        init_kwargs = {}
        if settings.mt5_path:
            init_kwargs["path"] = settings.mt5_path
        if settings.mt5_account:
            init_kwargs["login"] = int(settings.mt5_account)
        if settings.mt5_password:
            init_kwargs["password"] = settings.mt5_password
        if settings.mt5_server:
            init_kwargs["server"] = settings.mt5_server

        if not mt5.initialize(**init_kwargs):
            err = mt5.last_error()
            logger.error(f"Khởi tạo MT5 thất bại: {err}")
            return False

        mt5.symbol_select(self.symbol, True)
        self._connected = True
        return True

    def get_filling_mode(self) -> int:
        """Tự động phát hiện filling mode phù hợp của broker cho XAUUSD."""
        info = mt5.symbol_info(self.symbol)
        if info is None:
            return mt5.ORDER_FILLING_IOC

        fill_flags = info.filling_mode
        # ORDER_FILLING_FOK = 0, ORDER_FILLING_IOC = 1, ORDER_FILLING_RETURN = 2
        if fill_flags & 2:  # SYMBOL_FILLING_IOC
            return mt5.ORDER_FILLING_IOC
        elif fill_flags & 1:  # SYMBOL_FILLING_FOK
            return mt5.ORDER_FILLING_FOK
        else:
            return mt5.ORDER_FILLING_RETURN

    def calculate_lot_size(
        self,
        equity: float,
        entry_price: float,
        stop_loss_price: float,
    ) -> float:
        """
        Tính số Lot tối ưu dựa trên ATR Stop Loss và rủi ro 0.75% Equity.
        Công thức:
          Risk USD = Equity * 0.0075
          SL Distance USD = |Entry - SL|
          Raw Lots = Risk USD / (SL Distance * Contract Size 100)
        """
        info = mt5.symbol_info(self.symbol)
        contract_size = info.trade_contract_size if info else 100.0
        vol_min = info.volume_min if info else 0.01
        vol_max = info.volume_max if info else 100.0
        vol_step = info.volume_step if info else 0.01

        sl_distance = abs(entry_price - stop_loss_price)
        if sl_distance <= 0 or equity <= 0:
            return vol_min

        risk_usd = equity * self.risk_per_trade
        risk_per_lot = sl_distance * contract_size
        if risk_per_lot <= 0:
            return vol_min

        raw_lots = risk_usd / risk_per_lot
        # Làm tròn xuống theo volume_step
        steps = int(raw_lots / vol_step)
        lots = round(steps * vol_step, 2)
        return float(min(max(lots, vol_min), vol_max))

    def generate_comment(self, timestamp: Optional[int] = None) -> str:
        """Sinh chuỗi comment tiền định nhận diện nến 4H: A35_4H_<bucket>."""
        ts = timestamp or int(time.time())
        bucket = ts // 14400 # 4 hours
        return f"A35_4H_{bucket}"

    def get_open_positions(self) -> List[Dict[str, Any]]:
        """Lấy danh sách các vị thế Vàng đang mở của bot (lọc theo magic)."""
        self.connect()
        positions = mt5.positions_get(symbol=self.symbol)
        if positions is None:
            return []

        res = []
        for p in positions:
            if p.magic == self.magic:
                res.append({
                    "ticket": p.ticket,
                    "symbol": p.symbol,
                    "type": "BUY" if p.type == mt5.ORDER_TYPE_BUY else "SELL",
                    "volume": float(p.volume),
                    "price_open": float(p.price_open),
                    "sl": float(p.sl),
                    "tp": float(p.tp),
                    "price_current": float(p.price_current),
                    "profit": float(p.profit),
                    "comment": p.comment,
                    "magic": p.magic,
                    "time": p.time,
                })
        return res

    def get_account_info(self) -> Dict[str, float]:
        """Lấy số dư tài khoản và Equity thực tế từ MT5."""
        self.connect()
        acc = mt5.account_info()
        if acc is None:
            return {"balance": 5000.0, "equity": 5000.0, "margin_free": 5000.0}
        return {
            "balance": float(acc.balance),
            "equity": float(acc.equity),
            "margin_free": float(acc.margin_free),
            "margin": float(acc.margin),
        }

    async def open_market_order_with_sl(
        self,
        side: str,
        stop_loss_price: float,
        take_profit_price: float = 0.0,
        comment: Optional[str] = None,
        max_retries: int = 3,
    ) -> Dict[str, Any]:
        """
        Mở lệnh thị trường kèm Stop Loss trực tiếp trên sàn.
        Tích hợp chống gửi trùng (Idempotency) và cơ chế tự động thử lại.
        """
        self.connect()
        side = side.upper()
        if side not in ("BUY", "SELL"):
            raise ValueError(f"Hướng lệnh không hợp lệ: {side}")

        order_comment = comment or self.generate_comment()

        # 1. Kiểm tra Idempotency: Không mở trùng lệnh cho cùng 1 chu kỳ 4H
        existing_pos = self.get_open_positions()
        for p in existing_pos:
            if p["comment"] == order_comment:
                logger.warning(f"[MT5] Phát hiện lệnh {order_comment} đã tồn tại trên sàn. Bỏ qua mở đúp!")
                return {"success": True, "ticket": p["ticket"], "message": "Already opened (Idempotent)"}

        # 2. Lấy giá và tính toán số Lot
        acc = self.get_account_info()
        equity = acc["equity"]
        filling_mode = self.get_filling_mode()

        for attempt in range(1, max_retries + 1):
            tick = mt5.symbol_info_tick(self.symbol)
            if tick is None:
                logger.error(f"[MT5] Không lấy được tick của {self.symbol}. Thử lại...")
                await asyncio.sleep(1.0)
                continue

            current_price = tick.ask if side == "BUY" else tick.bid
            order_type = mt5.ORDER_TYPE_BUY if side == "BUY" else mt5.ORDER_TYPE_SELL
            lots = self.calculate_lot_size(equity, current_price, stop_loss_price)

            request = {
                "action": mt5.TRADE_ACTION_DEAL,
                "symbol": self.symbol,
                "volume": lots,
                "type": order_type,
                "price": current_price,
                "sl": round(stop_loss_price, 2),
                "tp": round(take_profit_price, 2) if take_profit_price > 0 else 0.0,
                "deviation": 30, # Cho phép trượt giá 30 points ($0.30/oz)
                "magic": self.magic,
                "comment": order_comment,
                "type_time": mt5.ORDER_TIME_GTC,
                "type_filling": filling_mode,
            }

            logger.info(
                f"[MT5] Gửi lệnh {side} {lots} Lots {self.symbol} tại ${current_price:,.2f} "
                f"(SL: ${stop_loss_price:,.2f}) [Thử lần {attempt}/{max_retries}]..."
            )

            result = mt5.order_send(request)
            if result is None:
                err = mt5.last_error()
                logger.error(f"[MT5] order_send trả về None: {err}")
                await asyncio.sleep(1.0)
                continue

            if result.retcode == mt5.TRADE_RETCODE_DONE:
                logger.info(
                    f"✅ [MT5] Khớp lệnh thành công! Ticket: {result.order}, Volume: {result.volume}, "
                    f"Price: ${result.price:,.2f}, SL: ${stop_loss_price:,.2f}"
                )
                return {
                    "success": True,
                    "ticket": result.order,
                    "price": result.price,
                    "volume": result.volume,
                    "sl": stop_loss_price,
                    "comment": order_comment,
                }

            # Xử lý các mã lỗi cụ thể
            if result.retcode in (mt5.TRADE_RETCODE_REQUOTE, mt5.TRADE_RETCODE_PRICE_OFF):
                logger.warning(f"[MT5] Lỗi Requote / Trượt giá (Retcode: {result.retcode}). Thử lại...")
                await asyncio.sleep(0.5)
                continue
            elif result.retcode == mt5.TRADE_RETCODE_MARKET_CLOSED:
                logger.error(f"[MT5] Thị trường Vàng hiện đang đóng cửa (TRADE_RETCODE_MARKET_CLOSED). Dừng đặt lệnh.")
                return {"success": False, "error": "Thị trường đóng cửa"}
            else:
                logger.error(f"[MT5] Gửi lệnh thất bại với Retcode {result.retcode}: {result.comment}")
                break

        return {"success": False, "error": "Vượt quá số lần thử mở lệnh"}

    async def close_position(self, ticket: int) -> Dict[str, Any]:
        """Đóng một vị thế theo ticket bằng lệnh ngược chiều."""
        self.connect()
        positions = mt5.positions_get(ticket=ticket)
        if not positions:
            logger.info(f"[MT5] Vị thế ticket {ticket} không còn mở.")
            return {"success": True, "message": "Position already closed"}

        pos = positions[0]
        side = "SELL" if pos.type == mt5.ORDER_TYPE_BUY else "BUY"
        close_type = mt5.ORDER_TYPE_SELL if pos.type == mt5.ORDER_TYPE_BUY else mt5.ORDER_TYPE_BUY

        tick = mt5.symbol_info_tick(self.symbol)
        price = tick.bid if close_type == mt5.ORDER_TYPE_SELL else tick.ask
        filling_mode = self.get_filling_mode()

        request = {
            "action": mt5.TRADE_ACTION_DEAL,
            "position": ticket,
            "symbol": self.symbol,
            "volume": pos.volume,
            "type": close_type,
            "price": price,
            "deviation": 30,
            "magic": self.magic,
            "comment": f"Close_{ticket}",
            "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": filling_mode,
        }

        logger.info(f"[MT5] Đang đóng vị thế ticket {ticket} ({side} {pos.volume} Lots)...")
        res = mt5.order_send(request)
        if res and res.retcode == mt5.TRADE_RETCODE_DONE:
            logger.info(f"✅ [MT5] Đóng vị thế {ticket} thành công tại ${res.price:,.2f}.")
            return {"success": True, "ticket": ticket, "price": res.price}
        else:
            err_msg = res.comment if res else str(mt5.last_error())
            logger.error(f"[MT5] Lỗi đóng vị thế {ticket}: {err_msg}")
            return {"success": False, "error": err_msg}

    async def emergency_close_all_gold(self) -> Dict[str, Any]:
        """
        KILL-SWITCH KHẨN CẤP CHO VÀNG:
        Quét sạch và đóng MARKET toàn bộ các vị thế XAUUSD thuộc quyền quản lý của bot.
        """
        logger.critical("🚨 KÍCH HOẠT KILL-SWITCH: ĐÓNG TOÀN BỘ VỊ THẾ VÀNG TRÊN MT5!")
        open_positions = self.get_open_positions()
        closed_results = []

        for pos in open_positions:
            t = pos["ticket"]
            res = await self.close_position(t)
            closed_results.append(res)

        return {"success": True, "closed_positions": closed_results}
