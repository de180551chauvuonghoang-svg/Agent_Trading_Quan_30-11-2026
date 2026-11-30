import asyncio
import httpx
from datetime import datetime, timezone
from typing import Optional, Dict, Any, List
from src.config.settings import settings
from src.core.logging import logger
from src.notifications.discord_notifier import DiscordNotifier

class AlertBot:
    """
    Hệ thống phát thông báo cảnh báo đa kênh (Discord Webhook & Telegram Bot).
    Cung cấp giao diện thông nhất cho mọi sự kiện trong Paper / Live Trading:
      - notify_startup
      - notify_order_opened
      - notify_order_closed
      - notify_reconciliation_desync
      - notify_circuit_breaker
      - notify_daily_summary
      - notify_kill_switch
    """

    def __init__(self, discord: Optional[DiscordNotifier] = None):
        self.discord = discord or DiscordNotifier()
        self.telegram_token = settings.telegram_bot_token
        self.telegram_chat_id = settings.telegram_chat_id

    async def _send_telegram(self, text: str) -> bool:
        if not self.telegram_token or not self.telegram_chat_id:
            return False
        url = f"https://api.telegram.org/bot{self.telegram_token}/sendMessage"
        payload = {
            "chat_id": self.telegram_chat_id,
            "text": text,
            "parse_mode": "Markdown"
        }
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                res = await client.post(url, json=payload)
                return res.status_code == 200
        except Exception as e:
            logger.warning(f"Lỗi gửi Telegram: {e}")
            return False

    async def notify_startup(self, mode: str, symbols: List[str], equity: float) -> None:
        title = f"🚀 QUANT AGENT KHỞI ĐỘNG ({mode.upper()})"
        desc = f"Hệ thống Paper Trading Alpha v3.5 đã online và kết nối dữ liệu thành công."
        fields = [
            {"name": "Trading Mode", "value": f"`{mode.upper()}`", "inline": True},
            {"name": "Initial Balance", "value": f"${equity:,.2f}", "inline": True},
            {"name": "Symbols", "value": ", ".join(symbols), "inline": False},
            {"name": "Timeframe", "value": "4H (Donchian 20/10 + EMA 200 + ADX 20)", "inline": False},
        ]
        logger.info(f"STARTUP ALERT: Mode={mode}, Balance=${equity:,.2f}, Symbols={symbols}")
        await self.discord.send_embed(title=title, description=desc, color=DiscordNotifier.COLOR_BLUE, fields=fields)
        await self._send_telegram(f"🚀 *QUANT AGENT KHỞI ĐỘNG*\nMode: `{mode.upper()}`\nBalance: `${equity:,.2f}`\nSymbols: {', '.join(symbols)}")

    async def notify_order_opened(
        self,
        symbol: str,
        side: str,
        price: float,
        quantity: float,
        stop_loss: float,
        client_order_id: str
    ) -> None:
        color = DiscordNotifier.COLOR_GREEN if side.upper() == "BUY" else DiscordNotifier.COLOR_RED
        sl_pct = abs(price - stop_loss) / price * 100 if price > 0 else 0
        fields = [
            {"name": "Symbol", "value": symbol, "inline": True},
            {"name": "Side", "value": side.upper(), "inline": True},
            {"name": "Entry Price", "value": f"${price:,.4f}", "inline": True},
            {"name": "Quantity", "value": f"{quantity:.4f}", "inline": True},
            {"name": "Stop Loss (3.0x ATR)", "value": f"${stop_loss:,.4f} (-{sl_pct:.2f}%)", "inline": True},
            {"name": "Client Order ID", "value": f"`{client_order_id}`", "inline": False},
        ]
        logger.info(f"ORDER OPENED ALERT: {side} {symbol} Qty={quantity} Entry=${price} SL=${stop_loss}")
        await self.discord.send_embed(
            title=f"🟢 OPEN POSITION: {side.upper()} {symbol}",
            description="Lệnh Market đã khớp và Stop Loss tự động đặt trên sàn.",
            color=color,
            fields=fields
        )
        await self._send_telegram(f"🟢 *OPEN POSITION: {side.upper()} {symbol}*\nPrice: `${price:,.4f}`\nQty: `{quantity:.4f}`\nSL: `${stop_loss:,.4f}`")

    async def notify_order_closed(
        self,
        symbol: str,
        side: str,
        exit_price: float,
        pnl: float,
        reason: str
    ) -> None:
        color = DiscordNotifier.COLOR_GREEN if pnl >= 0 else DiscordNotifier.COLOR_RED
        fields = [
            {"name": "Symbol", "value": symbol, "inline": True},
            {"name": "Side Closed", "value": side.upper(), "inline": True},
            {"name": "Exit Price", "value": f"${exit_price:,.4f}", "inline": True},
            {"name": "PnL", "value": f"${pnl:+,.2f}", "inline": True},
            {"name": "Lý do thoát", "value": reason, "inline": False},
        ]
        logger.info(f"ORDER CLOSED ALERT: {symbol} PnL=${pnl:+,.2f} Reason={reason}")
        await self.discord.send_embed(
            title=f"🔒 POSITION CLOSED: {symbol}",
            description=f"Đã đóng toàn bộ vị thế. Lý do: {reason}",
            color=color,
            fields=fields
        )
        await self._send_telegram(f"🔒 *POSITION CLOSED: {symbol}*\nExit: `${exit_price:,.4f}`\nPnL: `${pnl:+,.2f}`\nReason: {reason}")

    async def notify_reconciliation_desync(self, issues: List[str]) -> None:
        fields = [{"name": f"Issue #{i+1}", "value": issue, "inline": False} for i, issue in enumerate(issues[:10])]
        logger.warning(f"RECONCILIATION DESYNC ALERT: {len(issues)} issues detected")
        await self.discord.send_embed(
            title="⚠️ STATE RECONCILIATION DESYNC DETECTED",
            description="Phát hiện sự bất đồng bộ giữa trạng thái trên sàn và bộ nhớ nội bộ. Hệ thống đang tự động điều chỉnh.",
            color=DiscordNotifier.COLOR_YELLOW,
            fields=fields
        )
        await self._send_telegram(f"⚠️ *RECONCILIATION DESYNC DETECTED*\n" + "\n".join(issues[:5]))

    async def notify_circuit_breaker(self, current_loss_pct: float, max_loss_pct: float) -> None:
        await self.discord.notify_circuit_breaker(current_loss_pct, max_loss_pct)
        await self._send_telegram(f"🚨 *CIRCUIT BREAKER TRIGGERED*\nLoss: `{current_loss_pct*100:.2f}%` / Limit: `{max_loss_pct*100:.2f}%`\nAll positions closed.")

    async def notify_daily_summary(self, date_str: str, equity: float, daily_pnl: float, open_positions_count: int) -> None:
        pnl_sign = "+" if daily_pnl >= 0 else ""
        fields = [
            {"name": "Date", "value": date_str, "inline": True},
            {"name": "Current Equity", "value": f"${equity:,.2f}", "inline": True},
            {"name": "Daily PnL", "value": f"${pnl_sign}{daily_pnl:,.2f}", "inline": True},
            {"name": "Active Positions", "value": str(open_positions_count), "inline": True},
        ]
        await self.discord.send_embed(
            title=f"📊 DAILY SUMMARY REPORT - {date_str}",
            description="Báo cáo tổng kết hiệu suất 24h qua.",
            color=DiscordNotifier.COLOR_BLUE,
            fields=fields
        )
        await self._send_telegram(f"📊 *DAILY SUMMARY REPORT - {date_str}*\nEquity: `${equity:,.2f}`\nPnL: `${pnl_sign}{daily_pnl:,.2f}`\nOpen Positions: {open_positions_count}")

    async def notify_kill_switch(self, reason: str) -> None:
        fields = [
            {"name": "Lý do kích hoạt", "value": reason, "inline": False},
            {"name": "Hành động đã xử lý", "value": "Hủy toàn bộ orders, đóng toàn bộ positions, dừng hệ thống", "inline": False}
        ]
        logger.critical(f"KILL-SWITCH ACTIVATED: {reason}")
        await self.discord.send_embed(
            title="🛑 EMERGENCY KILL-SWITCH ACTIVATED",
            description="Hệ thống đã nhận lệnh ngắt khẩn cấp và đóng toàn bộ vị thế thị trường.",
            color=DiscordNotifier.COLOR_RED,
            fields=fields
        )
        await self._send_telegram(f"🛑 *EMERGENCY KILL-SWITCH ACTIVATED*\nReason: {reason}\nAll positions wiped!")

    async def notify_v36_action(self, action: str, symbol: str, details: Dict[str, Any]) -> None:
        """Thông báo sự kiện quản trị vị thế Alpha v3.6 (Breakeven, Pyramiding, Chandelier)."""
        action = action.upper()
        if action == "BREAKEVEN":
            title = f"🛡️ [ALPHA V3.6] BREAKEVEN MOVED: {symbol}"
            desc = f"Vị thế đã đạt lợi nhuận >= +1.5R. Stop Loss đã được dời an toàn về hòa vốn (Breakeven)."
            color = DiscordNotifier.COLOR_BLUE
            fields = [
                {"name": "Symbol", "value": symbol, "inline": True},
                {"name": "Side", "value": str(details.get("side", "")), "inline": True},
                {"name": "New Stop Loss", "value": f"${details.get('new_sl', 0.0):,.4f}", "inline": True},
                {"name": "R-Multiple", "value": f"+{details.get('r_multiple', 1.5):.2f}R", "inline": True},
            ]
        elif action == "PYRAMID":
            title = f"🚀 [ALPHA V3.6] PYRAMID ORDER PLACED: {symbol}"
            desc = f"Vị thế đạt >= +1.5R và nến 4H đóng phá đỉnh/đáy mới. Kích hoạt nhồi thêm 50% khối lượng!"
            color = DiscordNotifier.COLOR_GREEN
            fields = [
                {"name": "Symbol", "value": symbol, "inline": True},
                {"name": "Pyramid Size", "value": str(details.get("pyramid_quantity") or details.get("volume", "")), "inline": True},
                {"name": "Fill Price", "value": f"${details.get('price', 0.0):,.4f}", "inline": True},
                {"name": "Order ID / Ticket", "value": f"`{details.get('client_order_id') or details.get('ticket', '')}`", "inline": False},
            ]
        elif action == "CHANDELIER":
            title = f"✨ [ALPHA V3.6] CHANDELIER TRAILING RATCHET: {symbol}"
            desc = f"Vị thế đạt siêu lợi nhuận >= +3.0R. Nâng chặn lãi bằng Chandelier Trailing Stop (2.0x ATR)."
            color = DiscordNotifier.COLOR_GREEN
            fields = [
                {"name": "Symbol", "value": symbol, "inline": True},
                {"name": "Side", "value": str(details.get("side", "")), "inline": True},
                {"name": "Ratchet SL", "value": f"${details.get('new_sl', 0.0):,.4f}", "inline": True},
                {"name": "R-Multiple", "value": f"+{details.get('r_multiple', 3.0):.2f}R", "inline": True},
            ]
        else:
            return

        logger.info(f"V3.6 ALERT: {action} on {symbol} - {details}")
        await self.discord.send_embed(title=title, description=desc, color=color, fields=fields)
        await self._send_telegram(f"*{title}*\n" + "\n".join(f"{f['name']}: {f['value']}" for f in fields))
