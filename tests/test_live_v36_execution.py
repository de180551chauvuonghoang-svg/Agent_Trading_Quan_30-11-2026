import pytest
from unittest.mock import MagicMock, AsyncMock, patch
from datetime import datetime, timezone

from src.execution.binance_executor import BinanceFuturesExecutor
from src.execution.mt5_executor import MT5Executor
from src.execution.mt5_reconciler import MT5StateReconciler
from src.notifications.alert_bot import AlertBot
from src.config.settings import settings

# -------------------------------------------------------------
# 1. Multi-Asset MT5 Lot Sizing Tests
# -------------------------------------------------------------
def test_mt5_multi_asset_lot_sizing():
    """Kiểm tra tính toán số lot chuẩn xác cho XAUUSD, USTEC, USDJPY theo tick_size và tick_value."""
    executor = MT5Executor(symbol="XAUUSD", risk_per_trade=0.012) # 1.20% Equity

    # A. Vàng XAUUSD ($5,000 vốn, risk $60)
    with patch("src.execution.mt5_executor.mt5.symbol_info") as mock_info:
        sym_gold = MagicMock()
        sym_gold.trade_contract_size = 100.0
        sym_gold.volume_min = 0.01
        sym_gold.volume_max = 100.0
        sym_gold.volume_step = 0.01
        sym_gold.trade_tick_size = 0.01
        sym_gold.trade_tick_value = 1.0
        mock_info.return_value = sym_gold

        # Entry 2000, SL 1980 -> sl_dist = $20
        # Risk USD = 5000 * 0.012 = $60
        # Risk per lot = (20 / 0.01) * 1.0 = $2,000
        # Lots = 60 / 2000 = 0.03 lot
        lots_gold = executor.calculate_lot_size(
            equity=5000.0,
            entry_price=2000.0,
            stop_loss_price=1980.0,
            symbol="XAUUSD"
        )
        assert lots_gold == 0.03

        # B. Chỉ số USTEC ($5,000 vốn, risk $60)
        sym_ustec = MagicMock()
        sym_ustec.trade_contract_size = 1.0
        sym_ustec.volume_min = 0.01
        sym_ustec.volume_max = 50.0
        sym_ustec.volume_step = 0.01
        sym_ustec.trade_tick_size = 0.25
        sym_ustec.trade_tick_value = 0.25
        mock_info.return_value = sym_ustec

        # Entry 18000, SL 17800 -> sl_dist = 200 pts
        # Risk per lot = (200 / 0.25) * 0.25 = $200
        # Lots = 60 / 200 = 0.30 lot
        lots_ustec = executor.calculate_lot_size(
            equity=5000.0,
            entry_price=18000.0,
            stop_loss_price=17800.0,
            symbol="USTEC"
        )
        assert lots_ustec == 0.30

        # C. Tiền tệ USDJPY ($5,000 vốn, risk $60)
        sym_usdjpy = MagicMock()
        sym_usdjpy.trade_contract_size = 100000.0
        sym_usdjpy.volume_min = 0.01
        sym_usdjpy.volume_max = 100.0
        sym_usdjpy.volume_step = 0.01
        sym_usdjpy.trade_tick_size = 0.001
        sym_usdjpy.trade_tick_value = 0.65
        mock_info.return_value = sym_usdjpy

        # Entry 150.000, SL 149.000 -> sl_dist = 1.000
        # Risk per lot = (1.0 / 0.001) * 0.65 = $650
        # Lots = 60 / 650 = 0.0923 -> 0.09 lot
        lots_usdjpy = executor.calculate_lot_size(
            equity=5000.0,
            entry_price=150.000,
            stop_loss_price=149.000,
            symbol="USDJPY"
        )
        assert lots_usdjpy == 0.09

# -------------------------------------------------------------
# 2. Binance Futures Alpha v3.6 Execution Tests
# -------------------------------------------------------------
@pytest.mark.asyncio
async def test_binance_v36_breakeven_move():
    """Kiểm tra Binance Executor tự động dời SL về Breakeven khi profit >= +1.5R."""
    executor = BinanceFuturesExecutor(api_key="test", api_secret="test", is_testnet=True)

    tracking_state = {
        "side": "BUY",
        "entry_price": 50000.0,
        "initial_sl": 48000.0, # initial_r = 2000.0
        "initial_r": 2000.0,
        "highest_high": 50000.0,
        "lowest_low": 50000.0,
        "current_sl": 48000.0,
        "quantity": 0.1,
        "client_order_id": "V36_BTCU_B_123456",
        "is_breakeven_moved": False,
        "is_pyramided": False,
    }

    # Giả lập giá tăng lên 53,100 -> profit = 3100 -> current_r = 1.55R >= 1.5R
    with patch.object(executor, "update_stop_loss_market", new_callable=AsyncMock) as mock_update_sl:
        mock_update_sl.return_value = {"orderId": 999, "status": "NEW"}

        actions = await executor.manage_position_v36(
            symbol="BTCUSDT",
            current_price=53100.0,
            high_price=53200.0,
            low_price=52900.0,
            atr=1000.0,
            is_new_extreme_close=False,
            tracking_state=tracking_state,
        )

        assert tracking_state["is_breakeven_moved"] is True
        assert len(actions) == 1
        assert actions[0]["action"] == "BREAKEVEN"
        # SL mới phải cao hơn entry_price (bù 0.1% phí taker)
        assert tracking_state["current_sl"] > 50000.0
        mock_update_sl.assert_called_once()

@pytest.mark.asyncio
async def test_binance_v36_pyramiding_and_chandelier():
    """Kiểm tra Binance Executor nhồi 50% khối lượng và kích hoạt Chandelier Trailing khi đạt +3.0R."""
    executor = BinanceFuturesExecutor(api_key="test", api_secret="test", is_testnet=True)

    tracking_state = {
        "side": "BUY",
        "entry_price": 50000.0,
        "initial_sl": 48000.0,
        "initial_r": 2000.0,
        "highest_high": 53000.0,
        "lowest_low": 49000.0,
        "current_sl": 50050.0,
        "quantity": 0.1,
        "client_order_id": "V36_BTCU_B_123456",
        "is_breakeven_moved": True,
        "is_pyramided": False,
    }

    # Giá tăng lên 56,500 (Current R = (56500 - 50000) / 2000 = 3.25R >= 3.0R)
    # is_new_extreme_close = True -> Kích hoạt CẢ Pyramiding VÀ Chandelier
    with patch.object(executor, "update_stop_loss_market", new_callable=AsyncMock) as mock_update_sl, \
         patch.object(executor, "_execute", new_callable=AsyncMock, create=True), \
         patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:

        mock_post_resp = MagicMock()
        mock_post_resp.json.return_value = {"orderId": 888, "status": "FILLED"}
        mock_post_resp.raise_for_status = MagicMock()
        mock_post.return_value = mock_post_resp
        mock_update_sl.return_value = {"orderId": 999, "status": "NEW"}

        actions = await executor.manage_position_v36(
            symbol="BTCUSDT",
            current_price=56500.0,
            high_price=57000.0, # HH = 57000
            low_price=56000.0,
            atr=1000.0,
            is_new_extreme_close=True,
            tracking_state=tracking_state,
        )

        action_types = [a["action"] for a in actions]
        assert "PYRAMID" in action_types
        assert "CHANDELIER" in action_types

        assert tracking_state["is_pyramided"] is True
        assert tracking_state["pyramid_quantity"] == 0.05 # 50% của 0.1
        # Chandelier SL = HH (57000) - 2.0 * ATR (1000) = 55,000.0
        assert tracking_state["current_sl"] == 55000.0

@pytest.mark.asyncio
async def test_binance_v36_chandelier_monotonicity():
    """Kiểm tra Chandelier Trailing Stop giữ nguyên tắc 1 chiều: Không bao giờ hạ SL khi giá điều chỉnh."""
    executor = BinanceFuturesExecutor(api_key="test", api_secret="test", is_testnet=True)

    tracking_state = {
        "side": "BUY",
        "entry_price": 50000.0,
        "initial_sl": 48000.0,
        "initial_r": 2000.0,
        "highest_high": 60000.0, # Đỉnh cao nhất từng đạt
        "lowest_low": 49000.0,
        "current_sl": 56000.0,   # Chandelier SL đã khóa tại 56,000 (60000 - 2*2000)
        "quantity": 0.1,
        "client_order_id": "V36_BTCU_B_123456",
        "is_breakeven_moved": True,
        "is_pyramided": True,
    }

    # Giá nến sau bị điều chỉnh về 57,000 với High chỉ đạt 58,000
    with patch.object(executor, "update_stop_loss_market", new_callable=AsyncMock) as mock_update_sl:
        actions = await executor.manage_position_v36(
            symbol="BTCUSDT",
            current_price=57000.0,
            high_price=58000.0,
            low_price=56500.0,
            atr=2500.0, # ATR nở to -> 58000 - 2.0*2500 = 53000 (thấp hơn 56000)
            is_new_extreme_close=False,
            tracking_state=tracking_state,
        )

        # Chandelier ratchet KHÔNG được hạ SL xuống 53000 mà phải giữ nguyên 56000
        assert tracking_state["current_sl"] == 56000.0
        assert len(actions) == 0
        mock_update_sl.assert_not_called()

# -------------------------------------------------------------
# 3. MT5 Alpha v3.6 Execution & Reconciler Tests
# -------------------------------------------------------------
@pytest.mark.asyncio
async def test_mt5_v36_position_management():
    """Kiểm tra MT5 Executor quản trị vị thế v3.6 (Breakeven & Chandelier)."""
    executor = MT5Executor(symbol="XAUUSD", magic_number=202604, risk_per_trade=0.012)

    position_dict = {
        "ticket": 777111,
        "symbol": "XAUUSD",
        "type": "BUY",
        "volume": 0.04,
        "price_open": 2000.0,
        "sl": 1970.0,
        "comment": "A35_4H_1234",
    }

    tracking_state = {
        "ticket": 777111,
        "symbol": "XAUUSD",
        "side": "BUY",
        "entry_price": 2000.0,
        "initial_sl": 1970.0, # R = 30.0
        "initial_r": 30.0,
        "highest_high": 2000.0,
        "lowest_low": 2000.0,
        "current_sl": 1970.0,
        "is_breakeven_moved": False,
        "is_pyramided": False,
    }

    with patch.object(executor, "modify_position_sl", return_value={"success": True}) as mock_mod_sl, \
         patch.object(executor, "open_pyramid_order", new_callable=AsyncMock) as mock_pyr:

        mock_pyr.return_value = {"success": True, "ticket": 777222, "volume": 0.02, "price": 2050.0}

        # Giá tăng lên 2050 -> profit = $50 -> 1.67R >= 1.5R + New Extreme Close
        actions = await executor.manage_position_v36(
            position_dict=position_dict,
            current_price=2050.0,
            high_price=2055.0,
            low_price=2045.0,
            atr=10.0,
            is_new_extreme_close=True,
            tracking_state=tracking_state,
        )

        action_types = [a["action"] for a in actions]
        assert "BREAKEVEN" in action_types
        assert any("PYRAMID" in act for act in action_types)
        assert tracking_state["is_breakeven_moved"] is True
        assert tracking_state["is_pyramided"] is True
        assert tracking_state["pyramid_ticket"] == 777222

@pytest.mark.asyncio
async def test_mt5_reconciler_recognizes_pyramid_positions():
    """Kiểm tra MT5 Reconciler nhận diện lệnh _PYR là một chân lệnh hợp lệ, không gây xung đột."""
    executor = MT5Executor(symbol="XAUUSD", magic_number=202604)
    local_positions = {
        "XAUUSD": {
            "ticket": 1001,
            "symbol": "XAUUSD",
            "side": "BUY",
            "entry_price": 2000.0,
            "lots": 0.04,
            "stop_loss": 2000.5,
        }
    }
    reconciler = MT5StateReconciler(executor=executor, local_positions=local_positions)

    # MT5 trả về 2 vị thế: base (ticket 1001) và pyramid (ticket 1002, comment có _PYR)
    mock_positions = [
        {
            "ticket": 1001,
            "symbol": "XAUUSD",
            "type": "BUY",
            "volume": 0.04,
            "price_open": 2000.0,
            "sl": 2000.5,
            "tp": 0.0,
            "comment": "A35_4H_1234",
        },
        {
            "ticket": 1002,
            "symbol": "XAUUSD",
            "type": "BUY",
            "volume": 0.02,
            "price_open": 2050.0,
            "sl": 2000.5,
            "tp": 0.0,
            "comment": "A35_4H_1234_PYR",
        }
    ]

    with patch.object(executor, "get_open_positions", return_value=mock_positions):
        report = await reconciler.reconcile()

        # Pyramid position được tự động nạp thành "XAUUSD_PYR1" (v3.7) hoặc "XAUUSD_PYR"
        pyr_key = "XAUUSD_PYR1" if "XAUUSD_PYR1" in local_positions else "XAUUSD_PYR"
        assert pyr_key in local_positions
        assert local_positions[pyr_key]["ticket"] == 1002
        assert local_positions[pyr_key]["is_pyramid"] is True
        # Base position vẫn an toàn nguyên vẹn
        assert local_positions["XAUUSD"]["ticket"] == 1001
        assert len(report.ghost_positions) == 0

# -------------------------------------------------------------
# 4. AlertBot v3.6 Notification Test
# -------------------------------------------------------------
@pytest.mark.asyncio
async def test_alert_bot_v36_notifications():
    """Kiểm tra thông báo AlertBot v3.6 cho Breakeven, Pyramid, và Chandelier."""
    bot = AlertBot()
    with patch.object(bot.discord, "send_embed", new_callable=AsyncMock) as mock_discord, \
         patch.object(bot, "_send_telegram", new_callable=AsyncMock) as mock_tg:

        mock_discord.return_value = True
        mock_tg.return_value = True

        # Test Breakeven
        await bot.notify_v36_action("BREAKEVEN", "BTCUSDT", {"side": "BUY", "new_sl": 50050.0, "r_multiple": 1.55})
        mock_discord.assert_called_once()
        mock_tg.assert_called_once()

        mock_discord.reset_mock()
        mock_tg.reset_mock()

        # Test Pyramid
        await bot.notify_v36_action("PYRAMID", "XAUUSD", {"volume": 0.02, "price": 2050.0, "ticket": 777222})
        mock_discord.assert_called_once()
        mock_tg.assert_called_once()

        mock_discord.reset_mock()
        mock_tg.reset_mock()

        # Test Chandelier
        await bot.notify_v36_action("CHANDELIER", "BTCUSDT", {"side": "BUY", "new_sl": 55000.0, "r_multiple": 3.25})
        mock_discord.assert_called_once()
        mock_tg.assert_called_once()
