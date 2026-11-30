import pytest
from unittest.mock import AsyncMock, patch
from src.notifications.discord_notifier import DiscordNotifier

@pytest.mark.asyncio
async def test_discord_notifier_no_url():
    notifier = DiscordNotifier(webhook_url=None)
    # Should not raise exception and return False
    result = await notifier.send_message("Test message")
    assert result is False

@pytest.mark.asyncio
async def test_discord_notifier_send_embed_success():
    notifier = DiscordNotifier(webhook_url="https://discord.com/api/webhooks/mock/test")
    
    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
        mock_response = AsyncMock()
        mock_response.status_code = 204
        mock_post.return_value = mock_response

        success = await notifier.notify_order_filled(
            symbol="BTC/USDT",
            side="BUY",
            price=95000.0,
            quantity=0.05,
            order_type="LIMIT",
            client_order_id="STRAT_BTC_12345"
        )
        assert success is True
        mock_post.assert_called_once()
        call_kwargs = mock_post.call_args.kwargs
        assert "json" in call_kwargs
        embeds = call_kwargs["json"]["embeds"]
        assert len(embeds) == 1
        assert "BUY BTC/USDT" in embeds[0]["title"]
