import httpx
from datetime import datetime, timezone
from typing import Optional, Dict, Any, List
from src.config.settings import settings
from src.core.logging import logger

class DiscordNotifier:
    """
    Service gửi thông báo thời gian thực về kênh Discord qua Webhook.
    Hỗ trợ Rich Embeds với màu sắc phân loại:
      - GREEN (0x00FF00): Vào lệnh thành công, Chốt lời (Take Profit)
      - RED (0xFF0000): Cắt lỗ (Stop Loss), Tin đỏ Blackout, Ngắt mạch Circuit Breaker
      - YELLOW (0xFFFF00): Cảnh báo rủi ro, Chạm ngưỡng Drawdown
      - BLUE (0x3498DB): Báo cáo trạng thái, Khởi động hệ thống
    """
    COLOR_GREEN = 0x2ECC71
    COLOR_RED = 0xE74C3C
    COLOR_YELLOW = 0xF1C40F
    COLOR_BLUE = 0x3498DB

    def __init__(self, webhook_url: Optional[str] = None):
        self.webhook_url = webhook_url or settings.discord_webhook_url

    async def send_message(self, content: str) -> bool:
        """Gửi tin nhắn văn bản thuần túy."""
        if not self.webhook_url:
            logger.debug("DISCORD_WEBHOOK_URL chưa được cấu hình, bỏ qua gửi thông báo.")
            return False

        payload = {"content": content}
        return await self._post(payload)

    async def send_embed(
        self,
        title: str,
        description: str,
        color: int = COLOR_BLUE,
        fields: Optional[List[Dict[str, Any]]] = None,
        footer: str = "Quant Trading Agent v2.0"
    ) -> bool:
        """Gửi thẻ Embed chuyên nghiệp có màu sắc và các trường dữ liệu."""
        if not self.webhook_url:
            logger.debug("DISCORD_WEBHOOK_URL chưa được cấu hình, bỏ qua gửi embed.")
            return False

        embed = {
            "title": title,
            "description": description,
            "color": color,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "footer": {"text": footer}
        }
        if fields:
            embed["fields"] = fields

        payload = {
            "embeds": [embed]
        }
        return await self._post(payload)

    async def notify_order_filled(
        self,
        symbol: str,
        side: str,
        price: float,
        quantity: float,
        order_type: str = "LIMIT",
        client_order_id: str = ""
    ) -> bool:
        """Thông báo khớp lệnh."""
        color = self.COLOR_GREEN if side.upper() == "BUY" else self.COLOR_RED
        fields = [
            {"name": "Symbol", "value": symbol, "inline": True},
            {"name": "Side", "value": side.upper(), "inline": True},
            {"name": "Price", "value": f"${price:,.2f}", "inline": True},
            {"name": "Quantity", "value": f"{quantity:.4f}", "inline": True},
            {"name": "Type", "value": order_type, "inline": True},
            {"name": "Client Order ID", "value": f"`{client_order_id}`", "inline": False},
        ]
        return await self.send_embed(
            title=f"🚀 ORDER FILLED: {side.upper()} {symbol}",
            description=f"Lệnh đã khớp thành công trên sàn.",
            color=color,
            fields=fields
        )

    async def notify_news_blackout(self, event_title: str, country: str, event_time: str, window_str: str) -> bool:
        """Thông báo kích hoạt khóa giao dịch trước tin tức đỏ."""
        fields = [
            {"name": "Sự kiện", "value": event_title, "inline": True},
            {"name": "Quốc gia", "value": country, "inline": True},
            {"name": "Thời gian ra tin (UTC)", "value": event_time, "inline": False},
            {"name": "Khung cấm mở lệnh", "value": window_str, "inline": False},
        ]
        return await self.send_embed(
            title="⛔ HARD NEWS BLACKOUT ACTIVATED",
            description="Tạm ngưng mở vị thế mới để tránh quét spread và biến động giật.",
            color=self.COLOR_RED,
            fields=fields
        )

    async def notify_circuit_breaker(self, current_loss_pct: float, max_allowed_pct: float) -> bool:
        """Thông báo ngắt mạch khẩn cấp khi chạm ngưỡng lỗ tối đa trong ngày."""
        fields = [
            {"name": "Mức lỗ hiện tại", "value": f"{current_loss_pct * 100:.2f}%", "inline": True},
            {"name": "Ngưỡng giới hạn", "value": f"{max_allowed_pct * 100:.2f}%", "inline": True},
            {"name": "Hành động", "value": "Đóng vị thế & Khóa giao dịch 24H", "inline": False},
        ]
        return await self.send_embed(
            title="🚨 CIRCUIT BREAKER TRIGGERED",
            description="Đã chạm ngưỡng Daily Drawdown tối đa. Hệ thống tự động khóa giao dịch bảo toàn vốn.",
            color=self.COLOR_RED,
            fields=fields
        )

    async def _post(self, payload: Dict[str, Any]) -> bool:
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                res = await client.post(self.webhook_url, json=payload)
                if res.status_code in (200, 204):
                    return True
                logger.warning(f"Gửi Discord webhook thất bại (Status {res.status_code}): {res.text}")
                return False
        except Exception as e:
            logger.error(f"Lỗi kết nối Discord Webhook: {e}")
            return False
