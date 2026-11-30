import pytest
from unittest.mock import AsyncMock, patch
from src.execution.binance_executor import BinanceFuturesExecutor
from src.execution.reconciler import StateReconciler

def test_generate_client_order_id_idempotency():
    executor = BinanceFuturesExecutor(api_key="test", api_secret="secret", is_testnet=True)
    
    # 2 timestamps within the same 4H bucket (e.g., 1700000000 and 1700001000)
    # 1700000000 // 14400 = 118055
    # 1700001000 // 14400 = 118055
    ts1 = 1700000000
    ts2 = 1700001000
    
    cid1 = executor.generate_client_order_id("BTCUSDT", "BUY", ts1)
    cid2 = executor.generate_client_order_id("BTCUSDT", "BUY", ts2)
    
    assert cid1 == cid2, "Client Order ID phải có tính idempotent trong cùng 1 nến 4H"
    assert len(cid1) <= 36, f"Client Order ID không được vượt quá 36 ký tự: {cid1} ({len(cid1)})"
    assert cid1.startswith("V35_BTCU_B_")
    
    # Khác side -> ID phải khác
    cid_sell = executor.generate_client_order_id("BTCUSDT", "SELL", ts1)
    assert cid_sell != cid1
    
    # Khác symbol -> ID phải khác
    cid_eth = executor.generate_client_order_id("ETHUSDT", "BUY", ts1)
    assert cid_eth != cid1

@pytest.mark.asyncio
async def test_reconciler_detects_orphan_and_missing_sl():
    mock_executor = AsyncMock(spec=BinanceFuturesExecutor)
    symbols = ["BTCUSDT", "ETHUSDT"]
    reconciler = StateReconciler(executor=mock_executor, symbols=symbols)
    
    # Exchange có vị thế BTCUSDT (Orphan Position vì local_positions rỗng)
    mock_executor.get_open_positions.return_value = {
        "BTCUSDT": {
            "symbol": "BTCUSDT",
            "side": "BUY",
            "units": 0.5,
            "entry_price": 60000.0,
            "unrealized_pnl": 50.0,
            "leverage": 1
        }
    }
    
    # Không có order nào trên sàn (Missing SL)
    mock_executor.get_open_orders.return_value = []
    
    # Giả lập place_stop_loss_market thành công
    mock_executor.place_stop_loss_market.return_value = {"orderId": 99999}
    
    result = await reconciler.reconcile()
    
    assert len(result["orphan_positions"]) == 1
    assert "BTCUSDT" in result["orphan_positions"]
    assert "BTCUSDT" in reconciler.local_positions
    assert reconciler.local_positions["BTCUSDT"]["units"] == 0.5
    
    # Kiểm tra tự động bổ sung Stop Loss cho Orphan Position
    assert "BTCUSDT" in result["missing_sl"]
    mock_executor.place_stop_loss_market.assert_called_once()

@pytest.mark.asyncio
async def test_reconciler_detects_ghost_position():
    mock_executor = AsyncMock(spec=BinanceFuturesExecutor)
    symbols = ["BTCUSDT", "ETHUSDT"]
    reconciler = StateReconciler(executor=mock_executor, symbols=symbols)
    
    # Local có vị thế ETHUSDT, nhưng trên sàn không có
    reconciler.local_positions["ETHUSDT"] = {
        "symbol": "ETHUSDT",
        "side": "BUY",
        "units": 2.0,
        "entry_price": 3000.0
    }
    
    mock_executor.get_open_positions.return_value = {}
    mock_executor.get_open_orders.return_value = []
    mock_executor.cancel_all_orders_for_symbol.return_value = {"success": True}
    
    result = await reconciler.reconcile()
    
    assert len(result["ghost_positions"]) == 1
    assert "ETHUSDT" in result["ghost_positions"]
    # ETHUSDT phải được xóa sạch khỏi local_positions
    assert "ETHUSDT" not in reconciler.local_positions
    mock_executor.cancel_all_orders_for_symbol.assert_called_with("ETHUSDT")

@pytest.mark.asyncio
async def test_emergency_kill_switch():
    executor = BinanceFuturesExecutor(api_key="test", api_secret="secret", is_testnet=True)
    
    # Mock get_open_positions
    executor.get_open_positions = AsyncMock(return_value={
        "BTCUSDT": {"symbol": "BTCUSDT", "side": "BUY", "units": 0.5, "entry_price": 60000.0},
        "SOLUSDT": {"symbol": "SOLUSDT", "side": "SELL", "units": 10.0, "entry_price": 150.0}
    })
    executor.cancel_all_orders_for_symbol = AsyncMock(return_value={"success": True})
    executor.close_position_market = AsyncMock(return_value={"success": True})
    
    res = await executor.emergency_kill_switch_close_all()
    
    assert res["success"] is True
    assert len(res["closed_positions"]) == 2
    assert executor.cancel_all_orders_for_symbol.call_count == 2
    assert executor.close_position_market.call_count == 2
