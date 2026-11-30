import asyncio
import signal
import sys
from datetime import datetime, timezone, time
from typing import Dict, Any, Optional

import pandas as pd
from src.config.settings import settings
from src.core.logging import logger
from src.core.redis import get_redis_client
from src.data_ingestion.crypto_ws import BinanceFuturesLiveIngestion
from src.data_ingestion.news_filter import HardNewsFilter
from src.execution.binance_executor import BinanceFuturesExecutor
from src.execution.reconciler import StateReconciler
from src.notifications.alert_bot import AlertBot
from src.risk.portfolio_risk_manager import PortfolioRiskManager
from src.strategies.regime_trend_strategy import (
    RegimeTrendStrategy,
    RegimeStrategyParameters,
    SignalType,
)

class PaperTradingOrchestrator:
    """
    Hệ thống điều phối chính Paper Trading 24/7 (Alpha v3.5 - 4H Multi-Asset Portfolio).
    Kết nối đồng bộ:
      1. WebSocket Kline Ingestion (4H combined stream)
      2. Cold Start REST Data Warm-up (250 1D + 120 4H)
      3. Hard News Filter (ForexFactory USD High-Impact Blackout)
      4. Regime Trend Strategy (Option B: Donchian 20/10 + EMA 200 + ADX 20)
      5. Portfolio Risk Manager (0.75% Risk, Max 3 Positions, Max 2 Directional, 4% Circuit Breaker)
      6. Binance Futures Testnet Executor & Auto Stop Loss (STOP_MARKET)
      7. Background State Reconciler (Every 60s)
      8. Multi-Channel Alert Bot (Discord & Telegram)
      9. Emergency Kill-Switch Watcher
    """

    def __init__(self):
        self.symbols = [s.upper() for s in settings.portfolio_symbols]
        self.timeframe = settings.portfolio_timeframe
        self.is_testnet = (settings.trading_mode.lower() == "testnet") or settings.crypto_testnet

        # Khởi tạo Alert Bot
        self.alert_bot = AlertBot()

        # Khởi tạo Executor & Reconciler
        self.executor = BinanceFuturesExecutor(
            api_key=settings.crypto_api_key,
            api_secret=settings.crypto_api_secret,
            is_testnet=self.is_testnet,
        )
        self.reconciler = StateReconciler(
            executor=self.executor,
            symbols=self.symbols,
        )

        # Khởi tạo Risk Manager theo thông số chuẩn Alpha v3.5
        self.risk_manager = PortfolioRiskManager(
            max_risk_per_trade=0.0075,      # 0.75% Equity / lệnh
            daily_max_drawdown=0.04,        # 4.0% Circuit Breaker
            max_open_positions=3,           # Tối đa 3 vị thế mở đồng thời
            max_directional_positions=2,    # Tối đa 2 vị thế cùng 1 chiều
            max_portfolio_leverage=2.5,     # Đòn bẩy danh mục tối đa 2.5x
            atr_multiplier_sl=3.0,          # Dừng lỗ ATR 3.0x
            atr_multiplier_tp=8.0,
        )

        # Khởi tạo Chiến lược Alpha v3.5 (Option B: Donchian 20/10 + Daily EMA 200 + ADX 20)
        self.strategy_params = RegimeStrategyParameters(
            model_type="OPTION_B",
            resample_timeframe="4h",
            use_macro_filter=True,
            regime_indicator="ADX",
            adx_threshold=20.0,
            donchian_entry_period=20,
            donchian_exit_period=10,
            atr_multiplier_sl=3.0,
        )
        self.strategy = RegimeTrendStrategy(self.strategy_params)

        # Khởi tạo Ingestion & News Filter
        self.news_filter = HardNewsFilter()
        self.ingestion = BinanceFuturesLiveIngestion(
            symbols=self.symbols,
            timeframe=self.timeframe,
            is_testnet=self.is_testnet,
            on_bar_close=self.handle_bar_close,
        )

        self._running = False
        self._background_tasks: list[asyncio.Task] = []
        self._redis_client = None

    async def initialize(self):
        """Khởi động hệ thống theo quy trình chuẩn Production."""
        logger.info("==================================================")
        logger.info("KHỞI TẠO HỆ THỐNG QUANT PAPER TRADING (ALPHA V3.5)")
        logger.info(f"Mode: {'TESTNET' if self.is_testnet else 'LIVE'} | Symbols: {', '.join(self.symbols)}")
        logger.info("==================================================")

        # 1. Kết nối Redis (nếu có)
        try:
            self._redis_client = await get_redis_client()
            self.news_filter.redis_client = self._redis_client
            logger.info("Kết nối Redis In-Memory Bus thành công.")
        except Exception as e:
            logger.warning(f"Không thể kết nối Redis, chạy chế độ fallback in-memory: {e}")

        # 2. Cold Start: Warm-up dữ liệu nến 1D và 4H
        await self.ingestion.warm_up_all()

        # 3. Nạp trước lịch tin tức ForexFactory
        try:
            await self.news_filter.get_economic_calendar()
            logger.info("Đã nạp lịch tin tức kinh tế ForexFactory thành công.")
        except Exception as e:
            logger.warning(f"Lỗi nạp tin tức ForexFactory: {e}")

        # 4. Đối soát trạng thái ban đầu (Cold Start Reconciliation)
        reconcile_result = await self.reconciler.reconcile()
        if reconcile_result.get("issues"):
            await self.alert_bot.notify_reconciliation_desync(reconcile_result["issues"])

        # 5. Lấy số dư tài khoản
        acc_info = await self.executor.get_account_info()
        current_equity = acc_info.get("total_wallet_balance", 10000.0)
        self.risk_manager.reset_daily_metrics_if_new_day(current_equity)

        # 6. Phát thông báo Startup
        await self.alert_bot.notify_startup(
            mode="Testnet" if self.is_testnet else "Live",
            symbols=self.symbols,
            equity=current_equity,
        )

    async def handle_bar_close(self, symbol: str, kline_info: Dict[str, Any], df_candle: pd.DataFrame):
        """
        Callback xử lý tín hiệu khi nến 4H chính thức đóng (k.x == True).
        """
        bar_close_time = datetime.fromtimestamp(kline_info["close_time"] / 1000.0, tz=timezone.utc)
        current_close = kline_info["close"]
        logger.info(f"[{symbol}] Nến 4H đóng tại ${current_close:,.4f} lúc {bar_close_time.strftime('%Y-%m-%d %H:%M:%S UTC')}")

        # 1. Kiểm tra Circuit Breaker nội bộ
        acc_info = await self.executor.get_account_info()
        current_equity = acc_info.get("total_wallet_balance", 10000.0)
        self.risk_manager.reset_daily_metrics_if_new_day(current_equity, bar_close_time)

        # 2. Sinh tín hiệu kỹ thuật từ RegimeTrendStrategy
        df_combined = self.ingestion.get_combined_dataframe(symbol)
        if df_combined.empty or len(df_combined) < 25:
            logger.warning(f"[{symbol}] Dữ liệu nến không đủ để tính chỉ báo (len={len(df_combined)})")
            return

        signals_df = self.strategy.generate_signals(df_combined)
        latest_bar = signals_df.iloc[-1]

        signal_val = latest_bar.get("signal", SignalType.HOLD.value)
        exit_long = bool(latest_bar.get("exit_long", False))
        exit_short = bool(latest_bar.get("exit_short", False))
        atr_val = float(latest_bar.get("atr", 0.0))

        # 3. Lấy vị thế hiện tại của symbol này từ Reconciler (SSOT)
        current_pos = self.reconciler.local_positions.get(symbol)

        # 4. Xử lý THOÁT LỆNH (Exit Signal) trước
        if current_pos:
            pos_side = current_pos["side"].upper()
            should_exit = False
            exit_reason = ""

            if pos_side == "BUY" and exit_long:
                should_exit = True
                exit_reason = "Tín hiệu Exit Long Donchian 10 chu kỳ"
            elif pos_side == "SELL" and exit_short:
                should_exit = True
                exit_reason = "Tín hiệu Exit Short Donchian 10 chu kỳ"

            if should_exit:
                logger.info(f"[{symbol}] Kích hoạt đóng vị thế {pos_side}: {exit_reason}")
                close_res = await self.executor.close_position_market(symbol)
                if close_res.get("success"):
                    entry_p = current_pos.get("entry_price", current_close)
                    units = current_pos.get("units", 0.0)
                    pnl = (current_close - entry_p) * units if pos_side == "BUY" else (entry_p - current_close) * units
                    self.risk_manager.record_closed_trade_pnl(pnl, current_equity)
                    await self.alert_bot.notify_order_closed(
                        symbol=symbol,
                        side=pos_side,
                        exit_price=current_close,
                        pnl=pnl,
                        reason=exit_reason,
                    )
                    # Cập nhật đối soát lại sau khi đóng
                    await self.reconciler.reconcile()
                    return

        # 5. Xử lý VÀO LỆNH MỚI (Entry Signal)
        if signal_val in (SignalType.BUY.value, SignalType.SELL.value):
            target_side = "BUY" if signal_val == SignalType.BUY.value else "SELL"

            # 5.1. Hard News Filter Check
            now_utc = datetime.now(timezone.utc)
            is_blackout, active_event = self.news_filter.is_news_blackout(now_utc)
            if is_blackout and active_event:
                logger.warning(
                    f"[{symbol}] Tín hiệu {target_side} bị chặn bởi HARD NEWS FILTER: "
                    f"{active_event.title} ({active_event.date_str})"
                )
                await self.alert_bot.discord.notify_news_blackout(
                    event_title=active_event.title,
                    country=active_event.country,
                    event_time=active_event.date_str,
                    window_str=f"-{settings.news_buffer_before_min}m đến +{settings.news_buffer_after_min}m",
                )
                return

            # 5.2. Portfolio Risk Assessment Check
            assessment = self.risk_manager.evaluate_order(
                symbol=symbol,
                side=target_side,
                current_price=current_close,
                atr=atr_val,
                account_equity=current_equity,
                open_positions=self.reconciler.local_positions,
            )

            if not assessment.allowed:
                logger.info(f"[{symbol}] Tín hiệu {target_side} bị Risk Manager từ chối: {assessment.reason}")
                return

            # 5.3. Thực thi lệnh qua BinanceFuturesExecutor
            client_oid = self.executor.generate_client_order_id(
                symbol=symbol,
                side=target_side,
                timestamp=kline_info["close_time"] // 1000,
            )

            logger.info(
                f"[{symbol}] THỎA ĐIỀU KIỆN MỞ VỊ THẾ: {target_side} Qty={assessment.position_size} "
                f"SL=${assessment.stop_loss_price:,.4f} | ClientOID={client_oid}"
            )

            order_res = await self.executor.place_market_order_with_sl(
                symbol=symbol,
                side=target_side,
                quantity=assessment.position_size,
                stop_loss_price=assessment.stop_loss_price,
                client_order_id=client_oid,
            )

            if order_res.get("success"):
                await self.alert_bot.notify_order_opened(
                    symbol=symbol,
                    side=target_side,
                    price=current_close,
                    quantity=assessment.position_size,
                    stop_loss=assessment.stop_loss_price,
                    client_order_id=client_oid,
                )
                # Chạy lại đối soát để đồng bộ vị thế mới
                await self.reconciler.reconcile()
            else:
                logger.error(f"[{symbol}] Gửi lệnh thất bại: {order_res.get('error')}")

    async def _periodic_reconciliation_loop(self):
        """Vòng lặp đối soát trạng thái định kỳ 60 giây."""
        while self._running:
            try:
                await asyncio.sleep(settings.state_reconciliation_interval_sec)
                res = await self.reconciler.reconcile()
                if res.get("issues"):
                    await self.alert_bot.notify_reconciliation_desync(res["issues"])
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Lỗi trong vòng lặp đối soát định kỳ: {e}")

    async def _periodic_news_refresh_loop(self):
        """Cập nhật lịch tin tức ForexFactory mỗi 4 tiếng."""
        while self._running:
            try:
                await asyncio.sleep(settings.news_cache_ttl_sec)
                await self.news_filter.get_economic_calendar()
                logger.info("Đã cập nhật mới lịch kinh tế ForexFactory.")
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Lỗi cập nhật lịch kinh tế định kỳ: {e}")

    async def _kill_switch_watcher_loop(self):
        """Lắng nghe tín hiệu Kill-Switch khẩn cấp qua Redis."""
        while self._running:
            try:
                await asyncio.sleep(5.0)
                if self._redis_client:
                    val = await self._redis_client.get("system:kill_switch")
                    if val and val.decode("utf-8").lower() in ("true", "1", "yes"):
                        logger.critical("NHẬN TÍN HIỆU KILL-SWITCH TỪ REDIS! TIẾN HÀNH DỪNG HỆ THỐNG...")
                        await self.executor.emergency_kill_switch_close_all()
                        await self.alert_bot.notify_kill_switch("Kích hoạt qua Redis Key `system:kill_switch`")
                        # Reset cờ
                        await self._redis_client.set("system:kill_switch", "false")
                        self.stop()
                        break
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Lỗi watcher Kill-Switch: {e}")

    async def _daily_summary_loop(self):
        """Báo cáo tổng kết hiệu suất hàng ngày lúc 00:05 UTC."""
        while self._running:
            try:
                now = datetime.now(timezone.utc)
                # Chờ đến 00:05 UTC hôm sau
                target = datetime.combine(now.date(), time(0, 5, 0), tzinfo=timezone.utc)
                if now >= target:
                    target = target.replace(day=now.day + 1)
                wait_sec = (target - now).total_seconds()
                await asyncio.sleep(wait_sec)

                acc_info = await self.executor.get_account_info()
                current_equity = acc_info.get("total_wallet_balance", 0.0)
                daily_pnl = self.risk_manager._daily_realized_pnl
                positions_count = len(self.reconciler.local_positions)

                await self.alert_bot.notify_daily_summary(
                    date_str=datetime.now(timezone.utc).strftime("%Y-%m-%d"),
                    equity=current_equity,
                    daily_pnl=daily_pnl,
                    open_positions_count=positions_count,
                )
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Lỗi gửi báo cáo Daily Summary: {e}")

    async def start(self):
        """Khởi động toàn bộ các luồng background và WebSocket stream."""
        self._running = True
        await self.initialize()

        # Khởi chạy các task background
        self._background_tasks = [
            asyncio.create_task(self._periodic_reconciliation_loop()),
            asyncio.create_task(self._periodic_news_refresh_loop()),
            asyncio.create_task(self._kill_switch_watcher_loop()),
            asyncio.create_task(self._daily_summary_loop()),
        ]

        logger.info("Tất cả tác vụ ngầm đã kích hoạt. Bắt đầu lắng nghe Binance WebSocket...")
        try:
            await self.ingestion.start()
        except asyncio.CancelledError:
            logger.info("Luồng WebSocket đã nhận lệnh dừng.")

    def stop(self):
        """Dừng hệ thống nhẹ nhàng."""
        self._running = False
        self.ingestion._running = False
        for t in self._background_tasks:
            t.cancel()
        logger.info("Đã phát tín hiệu dừng tới toàn bộ hệ thống Paper Trading.")

async def main():
    orchestrator = PaperTradingOrchestrator()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, lambda: orchestrator.stop())
        except (NotImplementedError, RuntimeError):
            # Trên Windows có thể add_signal_handler không khả dụng cho SIGINT
            pass

    try:
        await orchestrator.start()
    except KeyboardInterrupt:
        logger.info("Nhận tín hiệu dừng từ bàn phím (Ctrl+C). Đang tắt hệ thống...")
        orchestrator.stop()
    finally:
        await orchestrator.executor.close()
        logger.info("Hệ thống Paper Trading đã tắt an toàn.")

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
