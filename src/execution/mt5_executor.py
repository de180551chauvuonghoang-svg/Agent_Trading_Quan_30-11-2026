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
        risk_per_trade: float = 0.012,  # 1.20% Equity (Alpha v3.6)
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

    def get_filling_mode(self, symbol: Optional[str] = None) -> int:
        """Tự động phát hiện filling mode phù hợp của broker cho symbol."""
        sym = symbol.upper() if symbol else self.symbol
        info = mt5.symbol_info(sym)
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
        symbol: Optional[str] = None,
    ) -> float:
        """
        Tính số Lot tối ưu dựa trên ATR Stop Loss và rủi ro 1.20% Equity (Alpha v3.6).
        Tương thích đa tài sản (Vàng, Chỉ số, Tiền tệ FX) dựa trên tick_size và tick_value:
          Risk USD = Equity * risk_per_trade
          SL Distance = |Entry - SL|
          Risk Per Lot = (SL Distance / tick_size) * tick_value (hoặc sl_dist * contract_size)
          Raw Lots = Risk USD / Risk Per Lot
        """
        sym = symbol.upper() if symbol else self.symbol
        info = mt5.symbol_info(sym)
        contract_size = getattr(info, "trade_contract_size", 100.0) if info else 100.0
        vol_min = getattr(info, "volume_min", 0.01) if info else 0.01
        vol_max = getattr(info, "volume_max", 100.0) if info else 100.0
        vol_step = getattr(info, "volume_step", 0.01) if info else 0.01

        tick_size = getattr(info, "trade_tick_size", None)
        if not isinstance(tick_size, (int, float)) or tick_size <= 0:
            tick_size = getattr(info, "point", 0.01)
        if not isinstance(tick_size, (int, float)) or tick_size <= 0:
            tick_size = 0.01

        tick_value = getattr(info, "trade_tick_value", None)
        if not isinstance(tick_value, (int, float)) or tick_value <= 0:
            tick_value = None

        sl_distance = abs(entry_price - stop_loss_price)
        if sl_distance <= 0 or equity <= 0:
            return vol_min

        risk_usd = equity * self.risk_per_trade
        if tick_size > 0 and tick_value is not None:
            risk_per_lot = (sl_distance / tick_size) * tick_value
        else:
            risk_per_lot = sl_distance * contract_size

        if risk_per_lot <= 0:
            return vol_min

        raw_lots = risk_usd / risk_per_lot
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

    def modify_position_sl(self, ticket: int, new_sl: float, symbol: Optional[str] = None) -> Dict[str, Any]:
        """Dời Stop Loss của vị thế MT5 (TRADE_ACTION_SLTP)."""
        self.connect()
        sym = symbol.upper() if symbol else self.symbol
        positions = mt5.positions_get(ticket=ticket)
        if not positions:
            return {"success": False, "error": f"Position ticket {ticket} not found"}

        pos = positions[0]
        request = {
            "action": mt5.TRADE_ACTION_SLTP,
            "position": ticket,
            "symbol": sym,
            "sl": round(new_sl, 2),
            "tp": pos.tp,
        }
        res = mt5.order_send(request)
        if res and res.retcode == mt5.TRADE_RETCODE_DONE:
            logger.info(f"✅ [MT5 SL MODIFIED] Đã dời Stop Loss Ticket {ticket} ({sym}) sang ${new_sl:,.2f}.")
            return {"success": True, "ticket": ticket, "sl": new_sl}
        else:
            err_msg = res.comment if res else str(mt5.last_error())
            logger.error(f"[MT5] Lỗi dời SL Ticket {ticket}: {err_msg}")
            return {"success": False, "error": err_msg}

    async def open_pyramid_order(
        self,
        base_ticket: int,
        side: str,
        base_volume: float,
        current_sl: float,
        symbol: Optional[str] = None,
        base_comment: Optional[str] = None,
        tier: int = 1,
        size_mult: Optional[float] = None,
    ) -> Dict[str, Any]:
        """
        Mở thêm vị thế nhồi theo tầng (Pyramiding) cho MT5 (Alpha v3.7):
        - Tier 1: 50% volume lệnh gốc (hậu tố _PYR1).
        - Tier 2: 25% volume lệnh gốc (hậu tố _PYR2).
        - Stop Loss đặt theo quy tắc an toàn hoặc cùng mức SL hiện tại.
        """
        self.connect()
        sym = symbol.upper() if symbol else self.symbol
        info = mt5.symbol_info(sym)
        vol_min = info.volume_min if info else 0.01
        vol_max = info.volume_max if info else 100.0
        vol_step = info.volume_step if info else 0.01

        mult = size_mult or (settings.pyramid_size_mult if tier == 1 else settings.gold_pyramid2_size_mult)
        raw_pyr_vol = base_volume * mult
        steps = int(raw_pyr_vol / vol_step)
        pyr_volume = float(min(max(round(steps * vol_step, 2), vol_min), vol_max))

        pyr_suffix = f"_PYR{tier}"
        pyr_comment = f"{base_comment or f'T{base_ticket}'}{pyr_suffix}"[:31]

        # Kiểm tra nếu lệnh pyramid này đã mở rồi
        existing_pos = self.get_open_positions()
        for p in existing_pos:
            if p.get("comment") == pyr_comment:
                logger.info(f"[MT5 PYRAMID T{tier}] Vị thế nhồi {pyr_comment} đã tồn tại. Bỏ qua mở đúp.")
                return {"success": True, "ticket": p["ticket"], "message": "Already opened (Idempotent)"}

        tick = mt5.symbol_info_tick(sym)
        if tick is None:
            return {"success": False, "error": f"Cannot get tick for {sym}"}

        price = tick.ask if side.upper() == "BUY" else tick.bid
        order_type = mt5.ORDER_TYPE_BUY if side.upper() == "BUY" else mt5.ORDER_TYPE_SELL
        filling_mode = self.get_filling_mode(sym)

        request = {
            "action": mt5.TRADE_ACTION_DEAL,
            "symbol": sym,
            "volume": pyr_volume,
            "type": order_type,
            "price": price,
            "sl": round(current_sl, 2),
            "tp": 0.0,
            "deviation": 30,
            "magic": self.magic,
            "comment": pyr_comment,
            "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": filling_mode,
        }

        logger.info(f"🚀 [MT5 PYRAMID T{tier}] Gửi lệnh nhồi {int(mult*100)}% ({pyr_volume} Lots) {sym} {side} tại ${price:,.2f} [Comment: {pyr_comment}]...")
        res = mt5.order_send(request)
        if res and res.retcode == mt5.TRADE_RETCODE_DONE:
            logger.info(f"✅ [MT5 PYRAMID T{tier}] Khớp lệnh nhồi thành công! Ticket: {res.order}, Lots: {res.volume}, Price: ${res.price:,.2f}")
            return {
                "success": True,
                "ticket": res.order,
                "volume": res.volume,
                "price": res.price,
                "sl": current_sl,
                "comment": pyr_comment,
                "tier": tier,
            }
        else:
            err_msg = res.comment if res else str(mt5.last_error())
            logger.error(f"[MT5 PYRAMID T{tier}] Lỗi gửi lệnh nhồi: {err_msg}")
            return {"success": False, "error": err_msg}

    async def manage_position_v36(
        self,
        position_dict: Dict[str, Any],
        current_price: float,
        high_price: float,
        low_price: float,
        atr: float,
        is_new_extreme_close: bool,
        tracking_state: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        """
        Quản trị vị thế MT5 theo chuẩn Alpha v3.6:
        1. Cập nhật Highest High / Lowest Low.
        2. Dời Breakeven (khi profit >= +1.5R): Move SL về Entry Price (+ spread/points buffer).
        3. Pyramiding (khi profit >= +1.5R & chưa nhồi & nến đóng phá đỉnh/đáy mới):
           Mở thêm 50% Lot với comment gắn _PYR.
        4. Chandelier Trailing Stop (khi profit >= +3.0R):
           Ratchet SL 1 chiều: Long = Highest High - 2.0 * ATR; Short = Lowest Low + 2.0 * ATR.
        """
        if not settings.enable_v36_features:
            return []

        actions = []
        ticket = position_dict["ticket"]
        sym = position_dict.get("symbol", self.symbol)
        side = position_dict.get("type", "BUY").upper()
        entry_price = float(position_dict.get("price_open", current_price))
        current_sl = float(position_dict.get("sl", 0.0))

        initial_sl = float(tracking_state.get("initial_sl", current_sl))
        initial_r = float(tracking_state.get("initial_r", abs(entry_price - initial_sl)))
        if initial_r <= 0:
            initial_r = abs(entry_price - initial_sl) if abs(entry_price - initial_sl) > 0 else (entry_price * 0.01)
            tracking_state["initial_r"] = initial_r

        # Cập nhật Extreme Prices
        current_highest = float(tracking_state.get("highest_high", high_price))
        current_lowest = float(tracking_state.get("lowest_low", low_price))
        tracking_state["highest_high"] = max(current_highest, high_price)
        tracking_state["lowest_low"] = min(current_lowest, low_price)

        # Tính R-multiple hiện tại
        if side == "BUY":
            current_r = (current_price - entry_price) / initial_r
        else:
            current_r = (entry_price - current_price) / initial_r

        # Bước 1: Dời Breakeven (+1.5R)
        if current_r >= settings.pyramid_r_threshold and not tracking_state.get("is_breakeven_moved", False):
            info = mt5.symbol_info(sym)
            point = info.point if info else 0.01
            spread_buffer = (info.spread * point) if info else (0.25 if "XAU" in sym else 0.0)
            be_price = entry_price + spread_buffer if side == "BUY" else entry_price - spread_buffer

            better_sl = be_price > current_sl if side == "BUY" else (current_sl == 0.0 or be_price < current_sl)
            if better_sl:
                logger.info(f"🛡️ [MT5 BREAKEVEN] Ticket {ticket} ({sym} {side}) đạt {current_r:.2f}R >= 1.5R -> Dời SL về Breakeven ${be_price:,.2f}")
                mod_res = self.modify_position_sl(ticket, be_price, sym)
                if mod_res.get("success"):
                    tracking_state["is_breakeven_moved"] = True
                    tracking_state["current_sl"] = be_price
                    actions.append({
                        "action": "BREAKEVEN",
                        "symbol": sym,
                        "ticket": ticket,
                        "new_sl": be_price,
                        "r_multiple": current_r,
                    })

        # Bước 2: Pyramiding Tầng 1 (+1.5R & new extreme close & chưa nhồi Tầng 1)
        if (
            current_r >= settings.pyramid_r_threshold
            and not tracking_state.get("is_pyramided", False)
            and is_new_extreme_close
        ):
            base_vol = float(position_dict.get("volume", 0.01))
            cur_sl_for_pyr = tracking_state.get("current_sl", current_sl)
            logger.info(f"🚀 [MT5 PYRAMID T1] Ticket {ticket} ({sym} {side}) đạt {current_r:.2f}R + Phá đỉnh/đáy mới -> Kích hoạt lệnh nhồi Tầng 1 (50%)")
            pyr_res = await self.open_pyramid_order(
                base_ticket=ticket,
                side=side,
                base_volume=base_vol,
                current_sl=cur_sl_for_pyr,
                symbol=sym,
                base_comment=position_dict.get("comment"),
                tier=1,
            )
            if pyr_res.get("success"):
                tracking_state["is_pyramided"] = True
                tracking_state["pyramid_ticket"] = pyr_res.get("ticket")
                tracking_state["pyramid_ticket_1"] = pyr_res.get("ticket")
                actions.append({
                    "action": "PYRAMID_T1",
                    "symbol": sym,
                    "ticket": pyr_res.get("ticket"),
                    "volume": pyr_res.get("volume"),
                    "price": pyr_res.get("price"),
                    "tier": 1,
                })

        # Bước 2.5: Pyramiding Tầng 2 (+2.5R & new extreme close & đã nhồi T1 & chưa nhồi T2)
        if (
            settings.gold_max_pyramids >= 2
            and current_r >= settings.gold_pyramid2_r_threshold
            and tracking_state.get("is_pyramided", False)
            and not tracking_state.get("is_pyramided_t2", False)
            and is_new_extreme_close
        ):
            # Dời SL của Tầng 1 về BE của Tầng 1
            pyr1_ticket = tracking_state.get("pyramid_ticket_1")
            if pyr1_ticket and not tracking_state.get("is_be_moved_pyr1", False):
                open_pos_list = self.get_open_positions()
                pyr1_pos = next((p for p in open_pos_list if p.get("ticket") == pyr1_ticket), None)
                if pyr1_pos:
                    info = mt5.symbol_info(sym)
                    point = info.point if info else 0.01
                    spread_buf = (info.spread * point) if info else (0.25 if "XAU" in sym else 0.0)
                    pyr1_entry = float(pyr1_pos.get("price_open", current_price))
                    pyr1_be = pyr1_entry + spread_buf if side == "BUY" else pyr1_entry - spread_buf
                    self.modify_position_sl(pyr1_ticket, pyr1_be, sym)
                    tracking_state["is_be_moved_pyr1"] = True
                    logger.info(f"🛡️ [MT5 BREAKEVEN T1] Dời SL Pyramid T1 Ticket {pyr1_ticket} về BE ${pyr1_be:,.2f}")

            base_vol = float(position_dict.get("volume", 0.01))
            cur_sl_for_pyr2 = tracking_state.get("current_sl", current_sl)
            logger.info(f"🚀 [MT5 PYRAMID T2] Ticket {ticket} ({sym} {side}) đạt {current_r:.2f}R + Phá đỉnh/đáy mới -> Kích hoạt lệnh nhồi Tầng 2 (25%)")
            pyr2_res = await self.open_pyramid_order(
                base_ticket=ticket,
                side=side,
                base_volume=base_vol,
                current_sl=cur_sl_for_pyr2,
                symbol=sym,
                base_comment=position_dict.get("comment"),
                tier=2,
            )
            if pyr2_res.get("success"):
                tracking_state["is_pyramided_t2"] = True
                tracking_state["pyramid_ticket_2"] = pyr2_res.get("ticket")
                actions.append({
                    "action": "PYRAMID_T2",
                    "symbol": sym,
                    "ticket": pyr2_res.get("ticket"),
                    "volume": pyr2_res.get("volume"),
                    "price": pyr2_res.get("price"),
                    "tier": 2,
                })

        # Bước 3: Chandelier Trailing Stop (+3.0R) cho lệnh gốc và các chân pyramid
        if current_r >= settings.chandelier_r_threshold and atr > 0:
            if side == "BUY":
                trail_sl = tracking_state["highest_high"] - settings.chandelier_atr_mult * atr
                cur_sl_val = tracking_state.get("current_sl", current_sl)
                if trail_sl > cur_sl_val:
                    logger.info(f"✨ [MT5 CHANDELIER] Ticket {ticket} ({sym} BUY) đạt {current_r:.2f}R >= 3.0R -> Nâng Trailing SL lên ${trail_sl:,.2f}")
                    mod_res = self.modify_position_sl(ticket, trail_sl, sym)
                    if mod_res.get("success"):
                        tracking_state["current_sl"] = trail_sl
                        # Dời SL cho các chân pyramid
                        for pyr_key in ("pyramid_ticket_1", "pyramid_ticket_2"):
                            ptick = tracking_state.get(pyr_key)
                            if ptick:
                                self.modify_position_sl(ptick, trail_sl, sym)
                        actions.append({
                            "action": "CHANDELIER",
                            "symbol": sym,
                            "ticket": ticket,
                            "new_sl": trail_sl,
                            "r_multiple": current_r,
                        })
            else:
                trail_sl = tracking_state["lowest_low"] + settings.chandelier_atr_mult * atr
                cur_sl_val = tracking_state.get("current_sl", current_sl)
                if cur_sl_val == 0.0 or trail_sl < cur_sl_val:
                    logger.info(f"✨ [MT5 CHANDELIER] Ticket {ticket} ({sym} SELL) đạt {current_r:.2f}R >= 3.0R -> Hạ Trailing SL xuống ${trail_sl:,.2f}")
                    mod_res = self.modify_position_sl(ticket, trail_sl, sym)
                    if mod_res.get("success"):
                        tracking_state["current_sl"] = trail_sl
                        for pyr_key in ("pyramid_ticket_1", "pyramid_ticket_2"):
                            ptick = tracking_state.get(pyr_key)
                            if ptick:
                                self.modify_position_sl(ptick, trail_sl, sym)
                        actions.append({
                            "action": "CHANDELIER",
                            "symbol": sym,
                            "ticket": ticket,
                            "new_sl": trail_sl,
                            "r_multiple": current_r,
                        })

        return actions
