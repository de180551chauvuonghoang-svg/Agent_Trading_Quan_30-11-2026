import pytest
from unittest.mock import MagicMock, AsyncMock, patch
from datetime import datetime, timezone
from src.execution.mt5_executor import MT5Executor
from src.execution.mt5_reconciler import MT5StateReconciler
from src.data_ingestion.news_filter import ForexFactoryEvent

def test_mt5_calculate_lot_size():
    executor = MT5Executor(symbol="XAUUSD", risk_per_trade=0.0075)

    with patch("src.execution.mt5_executor.mt5.symbol_info") as mock_info:
        # Mock symbol info: contract_size=100, vol_min=0.01, vol_max=100.0, vol_step=0.01
        sym_obj = MagicMock()
        sym_obj.trade_contract_size = 100.0
        sym_obj.volume_min = 0.01
        sym_obj.volume_max = 100.0
        sym_obj.volume_step = 0.01
        mock_info.return_value = sym_obj

        # Vốn $5,000, rủi ro 0.75% = $37.50
        # Entry = 2000, SL = 1975 (Khoảng cách $25/oz)
        # 1 lot rủi ro = 25 * 100 = $2,500
        # Raw lots = 37.50 / 2500 = 0.015 -> 0.01 lot
        lots = executor.calculate_lot_size(
            equity=5000.0,
            entry_price=2000.0,
            stop_loss_price=1975.0,
        )
        assert lots == 0.01, f"Lots phải làm tròn chuẩn xác 0.01, thực tế: {lots}"

        # Vốn $20,000, rủi ro 0.75% = $150.00
        # Entry = 2000, SL = 1980 (Khoảng cách $20/oz)
        # 1 lot rủi ro = 20 * 100 = $2,000
        # Raw lots = 150 / 2000 = 0.075 -> 0.07 lot
        lots_large = executor.calculate_lot_size(
            equity=20000.0,
            entry_price=2000.0,
            stop_loss_price=1980.0,
        )
        assert lots_large == 0.07

@pytest.mark.asyncio
async def test_mt5_idempotency_prevents_duplicate_orders():
    executor = MT5Executor(symbol="XAUUSD", magic_number=202604)

    # Giả lập đã có 1 vị thế mở với comment 'A35_4H_118055'
    mock_pos = [
        {
            "ticket": 123456,
            "symbol": "XAUUSD",
            "type": "BUY",
            "volume": 0.02,
            "price_open": 2000.0,
            "comment": "A35_4H_118055",
            "magic": 202604,
        }
    ]

    with patch.object(executor, "connect", return_value=True), \
         patch.object(executor, "get_open_positions", return_value=mock_pos), \
         patch("src.execution.mt5_executor.mt5.order_send") as mock_order_send:

        # Thử mở lại lệnh với cùng comment A35_4H_118055
        res = await executor.open_market_order_with_sl(
            side="BUY",
            stop_loss_price=1980.0,
            comment="A35_4H_118055",
        )

        assert res["success"] is True
        assert res["message"] == "Already opened (Idempotent)"
        # Đảm bảo không gọi order_send lần 2
        mock_order_send.assert_not_called()

@pytest.mark.asyncio
async def test_mt5_emergency_kill_switch():
    executor = MT5Executor(symbol="XAUUSD", magic_number=202604)

    mock_positions = [
        {"ticket": 1001, "symbol": "XAUUSD", "type": "BUY", "volume": 0.02},
        {"ticket": 1002, "symbol": "XAUUSD", "type": "SELL", "volume": 0.01},
    ]

    with patch.object(executor, "get_open_positions", return_value=mock_positions), \
         patch.object(executor, "close_position", new_callable=AsyncMock) as mock_close:

        mock_close.return_value = {"success": True}
        res = await executor.emergency_close_all_gold()

        assert res["success"] is True
        assert len(res["closed_positions"]) == 2
        assert mock_close.call_count == 2
        mock_close.assert_any_call(1001)
        mock_close.assert_any_call(1002)

@pytest.mark.asyncio
async def test_mt5_reconciler_detects_missing_sl():
    mock_executor = MagicMock(spec=MT5Executor)
    reconciler = MT5StateReconciler(executor=mock_executor)

    # MT5 có vị thế nhưng sl == 0.0 (Missing SL)
    mock_executor.get_open_positions.return_value = [
        {
            "ticket": 7777,
            "symbol": "XAUUSD",
            "type": "BUY",
            "volume": 0.05,
            "price_open": 2000.0,
            "sl": 0.0, # Thiếu SL!
            "tp": 0.0,
        }
    ]

    with patch("src.execution.mt5_reconciler.mt5.order_send") as mock_modify:
        mock_res = MagicMock()
        mock_res.retcode = 10009 # TRADE_RETCODE_DONE
        mock_modify.return_value = mock_res

        report = await reconciler.reconcile()

        assert report.is_synced is False
        assert 7777 in report.missing_stop_losses
        mock_modify.assert_called_once()
        # sl mặc định đặt tại 2000 * 0.98 = 1960.0
        call_kwargs = mock_modify.call_args[0][0]
        assert call_kwargs["position"] == 7777
        assert call_kwargs["sl"] == 1960.0
