import hmac
import hashlib
import time
from datetime import datetime, timezone
from typing import Dict, Any, Optional, List, Tuple
import httpx
from src.config.settings import settings
from src.core.logging import logger

def generate_client_order_id(
    strategy_id: str,
    symbol: str,
    side: str,
    timestamp: Optional[datetime] = None,
    timeframe_seconds: int = 14400 # 4 hours = 14400 seconds
) -> str:
    """
    Sinh newClientOrderId tiền định (Deterministic Idempotent ID).
    Cùng một symbol, side và trong cùng 1 nến 4H thì luôn sinh ra cùng 1 ID.
    Nếu Binance nhận cùng 1 ID, sàn sẽ từ chối lệnh thứ 2 (chống gửi đúp khi mạng lag).
    Giới hạn độ dài clientOrderId của Binance là tối đa 36 ký tự.
    """
    dt = timestamp or datetime.now(timezone.utc)
    bucket = int(dt.timestamp()) // timeframe_seconds
    raw_str = f"{strategy_id}_{symbol}_{side}_{bucket}"
    # Mã hóa thành chuỗi ngắn gọn <= 32 ký tự
    short_hash = hashlib.md5(raw_str.encode()).hexdigest()[:12]
    client_id = f"V35_{symbol[:4]}_{side[:1]}_{short_hash}"
    return client_id

class BinanceFuturesExecutor:
    """
    Execution Agent kết nối Binance Futures Testnet / Live:
    - Ký xác thực HMAC-SHA256 chuẩn Binance.
    - Idempotency bắt buộc: Gắn newClientOrderId tiền định cho mọi lệnh.
    - Đặt lệnh Market kèm tự động gửi lệnh bảo vệ STOP_MARKET (reduceOnly=True).
    - Hỗ trợ đóng lệnh khẩn cấp, hủy toàn bộ lệnh và tra cứu số dư/vị thế thực tế.
    """
    def __init__(
        self,
        api_key: Optional[str] = None,
        api_secret: Optional[str] = None,
        is_testnet: bool = True
    ):
        self.api_key = api_key or settings.crypto_api_key
        self.api_secret = api_secret or settings.crypto_api_secret
        self.is_testnet = is_testnet
        self.base_url = (
            settings.binance_fapi_testnet_url if is_testnet else settings.binance_fapi_live_url
        )

    def _sign_params(self, params: Dict[str, Any]) -> Dict[str, Any]:
        """Tự động thêm timestamp và tạo chữ ký HMAC SHA256."""
        signed_params = params.copy()
        signed_params["timestamp"] = int(time.time() * 1000)
        query_string = "&".join(f"{k}={v}" for k, v in sorted(signed_params.items()))
        signature = hmac.new(
            self.api_secret.encode("utf-8"),
            query_string.encode("utf-8"),
            hashlib.sha256
        ).hexdigest()
        signed_params["signature"] = signature
        return signed_params

    def _get_headers(self) -> Dict[str, str]:
        return {
            "X-MBX-APIKEY": self.api_key,
            "Content-Type": "application/x-www-form-urlencoded"
        }

    def generate_client_order_id(
        self,
        symbol: str,
        side: str,
        timestamp: Optional[Any] = None,
        strategy_id: str = "V35",
        timeframe_seconds: int = 14400
    ) -> str:
        """Sinh newClientOrderId tiền định (Deterministic Idempotent ID)."""
        if isinstance(timestamp, (int, float)):
            dt = datetime.fromtimestamp(timestamp, tz=timezone.utc)
        elif isinstance(timestamp, datetime):
            dt = timestamp
        else:
            dt = datetime.now(timezone.utc)
        return generate_client_order_id(
            strategy_id=strategy_id,
            symbol=symbol,
            side=side,
            timestamp=dt,
            timeframe_seconds=timeframe_seconds
        )

    async def get_account_balance(self, client: Optional[httpx.AsyncClient] = None) -> Dict[str, float]:
        """Lấy số dư khả dụng và tổng vốn Equity thực tế từ sàn."""
        url = f"{self.base_url}/fapi/v2/account"
        params = self._sign_params({})
        headers = self._get_headers()

        async def _call(c: httpx.AsyncClient):
            resp = await c.get(url, params=params, headers=headers, timeout=10.0)
            resp.raise_for_status()
            data = resp.json()
            total_margin = float(data.get("totalMarginBalance", 10000.0))
            available_balance = float(data.get("availableBalance", 10000.0))
            return {
                "equity": total_margin,
                "available_balance": available_balance
            }

        if client:
            return await _call(client)
        async with httpx.AsyncClient() as async_client:
            return await _call(async_client)

    async def get_open_positions(self, client: Optional[httpx.AsyncClient] = None) -> List[Dict[str, Any]]:
        """Lấy danh sách các vị thế đang thực sự mở trên Binance (positionAmt != 0)."""
        url = f"{self.base_url}/fapi/v2/positionRisk"
        params = self._sign_params({})
        headers = self._get_headers()

        async def _call(c: httpx.AsyncClient):
            resp = await c.get(url, params=params, headers=headers, timeout=10.0)
            resp.raise_for_status()
            data = resp.json()
            open_pos = []
            for item in data:
                amt = float(item.get("positionAmt", 0.0))
                if abs(amt) > 0:
                    open_pos.append({
                        "symbol": item.get("symbol"),
                        "position_amt": amt,
                        "entry_price": float(item.get("entryPrice", 0.0)),
                        "mark_price": float(item.get("markPrice", 0.0)),
                        "unrealized_profit": float(item.get("unRealizedProfit", 0.0)),
                        "liquidation_price": float(item.get("liquidationPrice", 0.0)),
                        "leverage": int(item.get("leverage", 1)),
                        "side": "BUY" if amt > 0 else "SELL"
                    })
            return open_pos

        if client:
            return await _call(client)
        async with httpx.AsyncClient() as async_client:
            return await _call(async_client)

    async def get_open_orders(self, symbol: Optional[str] = None, client: Optional[httpx.AsyncClient] = None) -> List[Dict[str, Any]]:
        """Lấy danh sách các lệnh chờ (Open Orders) trên sàn."""
        url = f"{self.base_url}/fapi/v1/openOrders"
        req_params: Dict[str, Any] = {}
        if symbol:
            req_params["symbol"] = symbol.upper()
        params = self._sign_params(req_params)
        headers = self._get_headers()

        async def _call(c: httpx.AsyncClient):
            resp = await c.get(url, params=params, headers=headers, timeout=10.0)
            resp.raise_for_status()
            return resp.json()

        if client:
            return await _call(client)
        async with httpx.AsyncClient() as async_client:
            return await _call(async_client)

    async def place_market_order_with_sl(
        self,
        symbol: str,
        side: str,
        quantity: float,
        stop_loss_price: float,
        client_order_id: Optional[str] = None,
        client: Optional[httpx.AsyncClient] = None
    ) -> Dict[str, Any]:
        """
        Gửi lệnh Market mở vị thế có kèm Idempotent Client ID,
        đồng thời lập tức đặt kèm lệnh bảo vệ STOP_MARKET (reduceOnly=True).
        """
        symbol = symbol.upper()
        side = side.upper()
        cid = client_order_id or generate_client_order_id("V35", symbol, side)

        # 1. Gửi lệnh MARKET mở vị thế
        order_params = self._sign_params({
            "symbol": symbol,
            "side": side,
            "type": "MARKET",
            "quantity": quantity,
            "newClientOrderId": cid
        })
        headers = self._get_headers()
        url = f"{self.base_url}/fapi/v1/order"

        async def _execute(c: httpx.AsyncClient):
            logger.info(f"Gửi lệnh MARKET {side} {quantity} {symbol} [CID: {cid}]...")
            resp = await c.post(url, params=order_params, headers=headers, timeout=10.0)
            resp.raise_for_status()
            entry_order = resp.json()
            logger.info(f"Khớp lệnh MARKET {symbol} thành công. OrderId: {entry_order.get('orderId')}")

            # 2. Đặt lệnh STOP_MARKET bảo vệ vốn (reduceOnly)
            sl_side = "SELL" if side == "BUY" else "BUY"
            sl_cid = f"SL_{cid[:28]}"
            sl_params = self._sign_params({
                "symbol": symbol,
                "side": sl_side,
                "type": "STOP_MARKET",
                "stopPrice": round(stop_loss_price, 4),
                "closePosition": "true",  # Đóng toàn bộ vị thế khi chạm SL
                "newClientOrderId": sl_cid
            })

            try:
                sl_resp = await c.post(url, params=sl_params, headers=headers, timeout=10.0)
                sl_resp.raise_for_status()
                sl_order = sl_resp.json()
                logger.info(f"Đã đặt Stop Loss bảo vệ cho {symbol} tại {stop_loss_price}. SL OrderId: {sl_order.get('orderId')}")
                entry_order["stop_loss_order"] = sl_order
            except Exception as e:
                logger.critical(f"⚠️ CẢNH BÁO: Không thể đặt Stop Loss tự động trên sàn cho {symbol}: {e}")
                entry_order["stop_loss_error"] = str(e)

            return entry_order

        if client:
            return await _execute(client)
        async with httpx.AsyncClient() as async_client:
            return await _execute(async_client)

    async def place_stop_loss_market(
        self,
        symbol: str,
        side: str,
        stop_price: float,
        client: Optional[httpx.AsyncClient] = None
    ) -> Dict[str, Any]:
        """Đặt riêng một lệnh STOP_MARKET để bảo vệ vị thế (closePosition=True)."""
        symbol = symbol.upper()
        sl_side = "SELL" if side.upper() == "BUY" else "BUY"
        cid = f"SL_{symbol[:4]}_{int(time.time())}"
        url = f"{self.base_url}/fapi/v1/order"
        sl_params = self._sign_params({
            "symbol": symbol,
            "side": sl_side,
            "type": "STOP_MARKET",
            "stopPrice": round(stop_price, 4),
            "closePosition": "true",
            "newClientOrderId": cid
        })
        headers = self._get_headers()

        async def _execute(c: httpx.AsyncClient):
            resp = await c.post(url, params=sl_params, headers=headers, timeout=10.0)
            resp.raise_for_status()
            return resp.json()

        if client:
            return await _execute(client)
        async with httpx.AsyncClient() as async_client:
            return await _execute(async_client)

    async def close_position_market(
        self,
        symbol: str,
        side: Optional[str] = None,
        quantity: Optional[float] = None,
        reason: str = "STRATEGY_EXIT",
        client: Optional[httpx.AsyncClient] = None
    ) -> Dict[str, Any]:
        """
        Đóng vị thế hiện tại bằng lệnh MARKET (reduceOnly=True)
        và hủy bỏ toàn bộ lệnh chờ SL tương ứng.
        """
        symbol = symbol.upper()

        async def _execute(c: httpx.AsyncClient):
            nonlocal side, quantity
            if side is None or quantity is None:
                positions = await self.get_open_positions(client=c)
                pos_list = positions.values() if isinstance(positions, dict) else positions
                target_pos = next((p for p in pos_list if p["symbol"] == symbol), None)
                if not target_pos:
                    logger.info(f"Không tìm thấy vị thế mở cho {symbol} để đóng.")
                    await self.cancel_all_orders_for_symbol(symbol, client=c)
                    return {"success": True, "symbol": symbol, "message": "Position already closed"}
                side = target_pos["side"]
                quantity = abs(target_pos.get("position_amt", target_pos.get("units", 0.0)))

            close_side = "SELL" if side.upper() == "BUY" else "BUY"
            url = f"{self.base_url}/fapi/v1/order"

            order_params = self._sign_params({
                "symbol": symbol,
                "side": close_side,
                "type": "MARKET",
                "quantity": quantity,
                "reduceOnly": "true"
            })
            headers = self._get_headers()

            logger.info(f"Đang đóng vị thế {symbol} ({close_side} {quantity}) do {reason}...")
            resp = await c.post(url, params=order_params, headers=headers, timeout=10.0)
            resp.raise_for_status()
            res = resp.json()

            # Hủy các lệnh Stop Loss chờ còn lại của symbol này
            await self.cancel_all_orders_for_symbol(symbol, client=c)
            return {"success": True, "symbol": symbol, "response": res}

        if client:
            return await _execute(client)
        async with httpx.AsyncClient() as async_client:
            return await _execute(async_client)

    async def cancel_all_orders_for_symbol(self, symbol: str, client: Optional[httpx.AsyncClient] = None):
        """Hủy toàn bộ lệnh chờ cho 1 symbol."""
        url = f"{self.base_url}/fapi/v1/allOpenOrders"
        params = self._sign_params({"symbol": symbol.upper()})
        headers = self._get_headers()

        async def _execute(c: httpx.AsyncClient):
            try:
                resp = await c.delete(url, params=params, headers=headers, timeout=10.0)
                logger.info(f"Đã hủy toàn bộ lệnh chờ cho {symbol}.")
                return resp.json()
            except Exception as e:
                logger.warning(f"Lỗi khi hủy lệnh chờ cho {symbol}: {e}")
                return None

        if client:
            return await _execute(client)
        async with httpx.AsyncClient() as async_client:
            return await _execute(async_client)

    async def emergency_kill_switch_close_all(self, client: Optional[httpx.AsyncClient] = None) -> Dict[str, Any]:
        """
        KILL-SWITCH KHẨN CẤP:
        Lập tức quét sạch toàn bộ vị thế trên sàn, đóng MARKET toàn bộ và hủy sạch lệnh chờ.
        """
        logger.critical("🚨 KÍCH HOẠT KILL-SWITCH: ĐÓNG TOÀN BỘ VỊ THẾ VÀ HỦY SẠCH LỆNH CHỜ!")
        results = []

        async def _execute(c: httpx.AsyncClient):
            positions = await self.get_open_positions(client=c)
            pos_list = positions.values() if isinstance(positions, dict) else positions
            for pos in pos_list:
                sym = pos["symbol"]
                amt = abs(pos.get("position_amt", pos.get("units", 0.0)))
                side = pos["side"]
                await self.cancel_all_orders_for_symbol(sym, client=c)
                res = await self.close_position_market(sym, side, amt, reason="KILL_SWITCH", client=c)
                results.append(res)
            return {"success": True, "closed_positions": results}

        if client:
            return await _execute(client)
        async with httpx.AsyncClient() as async_client:
            return await _execute(async_client)
