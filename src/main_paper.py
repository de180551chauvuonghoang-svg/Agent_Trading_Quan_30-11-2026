import asyncio
from pathlib import Path
import signal
import sys
from datetime import datetime, timezone, time, timedelta
from typing import Dict, Any, Optional, List

import pandas as pd
from src.config.settings import settings
from src.core.logging import logger
from src.core.redis_client import get_redis_client
from src.data_ingestion.crypto_ws import BinanceFuturesLiveIngestion
from src.data_ingestion.mt5_feed import MT5LiveFeed
from src.data_ingestion.news_filter import HardNewsFilter
from src.execution.binance_executor import BinanceFuturesExecutor
from src.execution.reconciler import StateReconciler
from src.execution.mt5_executor import MT5Executor
from src.execution.mt5_reconciler import MT5StateReconciler
from src.notifications.alert_bot import AlertBot
from src.risk.portfolio_risk_manager import PortfolioRiskManager
from src.strategies.regime_trend_strategy import (
    RegimeTrendStrategy,
    RegimeStrategyParameters,
    SignalType,
)
from src.strategies.gold_strategy import (
    GoldStrategy,
    GoldStrategyConfig,
    GoldStrategyType,
)
from src.database.sqlite_store import sqlite_store

class PaperTradingOrchestrator:
    """
    Hệ thống điều phối chính Paper Trading 24/7 Đa Thị Trường (Crypto & Vàng MT5):
    - Chạy song song:
      1. Thị trường Crypto: Binance Futures Testnet (Danh mục 5 coin Alpha v3.5 - 4H)
      2. Thị trường Vàng: MetaTrader 5 Demo (XAU/USD Donchian Trend - 4H)
    - Tích hợp chung:
      + Bộ lọc tin đỏ ForexFactory (Hard News Filter): Khóa mở lệnh USD cho cả Crypto & Vàng.
      + Hệ thống đối soát trạng thái thực tế (SSOT Reconciler) độc lập cho từng sàn.
      + Cảnh báo đa kênh thời gian thực (Discord Webhook & Telegram Bot).
      + Emergency Kill-Switch tự động đóng sạch toàn bộ vị thế trên cả Binance và MT5.
    """

    def __init__(self):
        self.enable_crypto = settings.enable_crypto
        self.enable_gold = settings.enable_gold

        self.alert_bot = AlertBot()
        self.news_filter = HardNewsFilter()
        self._running = False
        self._background_tasks: List[asyncio.Task] = []
        self._redis_client = None

        # 1. Khởi tạo Thành phần Crypto (Binance Futures)
        self.crypto_symbols = [s.upper() for s in settings.portfolio_symbols]
        self.crypto_timeframe = settings.portfolio_timeframe
        self.is_crypto_testnet = (settings.trading_mode.lower() == "testnet") or settings.crypto_testnet

        self.crypto_executor = BinanceFuturesExecutor(
            api_key=settings.crypto_api_key,
            api_secret=settings.crypto_api_secret,
            is_testnet=self.is_crypto_testnet,
        )
        self.crypto_reconciler = StateReconciler(
            executor=self.crypto_executor,
            symbols=self.crypto_symbols,
        )
        self.crypto_risk_manager = PortfolioRiskManager(
            max_risk_per_trade=settings.max_account_risk_per_trade,  # 1.20% Alpha v3.7
            daily_max_drawdown=settings.daily_max_drawdown,          # 4.0% Circuit Breaker
            max_open_positions=settings.max_concurrent_trades,       # Tối đa 4 vị thế mở
            max_directional_positions=settings.max_directional_positions, # Tối đa 3 vị thế cùng chiều
            max_portfolio_leverage=settings.max_portfolio_leverage,  # Đòn bẩy tối đa 3.5x
            atr_multiplier_sl=3.0,
            atr_multiplier_tp=8.0,
        )
        self.crypto_strategy = RegimeTrendStrategy(RegimeStrategyParameters(
            model_type="OPTION_B",
            resample_timeframe="4h",
            use_macro_filter=True,
            regime_indicator="ADX",
            adx_threshold=20.0,
            donchian_entry_period=20,
            donchian_exit_period=10,
            atr_multiplier_sl=3.0,
        ))
        self.crypto_ingestion = BinanceFuturesLiveIngestion(
            symbols=self.crypto_symbols,
            timeframe=self.crypto_timeframe,
            is_testnet=self.is_crypto_testnet,
            on_bar_close=self.handle_crypto_bar_close,
        )
        self.crypto_tracking_states: Dict[str, Dict[str, Any]] = {}

        # 2. Khởi tạo Thành phần Vàng / MT5 Gatekept Assets
        self.mt5_symbols = [s.upper() for s in settings.mt5_symbols]
        self.gold_symbol = settings.gold_symbol
        self.gold_executor = MT5Executor(
            symbol=self.gold_symbol,
            magic_number=settings.gold_magic_number,
            risk_per_trade=settings.gold_risk_per_trade,  # 1.20% Alpha v3.6
        )
        self.gold_reconciler = MT5StateReconciler(executor=self.gold_executor)
        self.gold_strategy = GoldStrategy(GoldStrategyConfig(
            strategy_type=GoldStrategyType.OPTION_A_4H_DONCHIAN,
            donchian_entry_period=20,
            donchian_exit_period=10,
            adx_threshold=20.0,
            macro_ema_period=200,
            sl_multiplier=3.0,
        ))
        self.gold_feed = MT5LiveFeed(
            symbol=self.gold_symbol,
            timeframe_name="4h",
            on_bar_close=self.handle_gold_bar_close,
        )
        self.gold_tracking_states: Dict[int, Dict[str, Any]] = {}

    async def initialize(self):
        """Khởi động hệ thống theo quy trình chuẩn Production."""
        from src.config.freeze_guard import verify_freeze_integrity
        verify_freeze_integrity()

        logger.info("==================================================")
        logger.info("KHỞI TẠO HỆ THỐNG QUANT MULTI-MARKET PAPER TRADING")
        logger.info(f"Crypto Enabled: {self.enable_crypto} | Gold MT5 Enabled: {self.enable_gold}")
        logger.info("==================================================")

        # 1. Kết nối Redis In-Memory Bus
        try:
            client = await get_redis_client()
            await asyncio.wait_for(client.ping(), timeout=1.0)
            self._redis_client = client
            self.news_filter.redis_client = self._redis_client
            logger.info("Kết nối Redis In-Memory Bus thành công.")
        except Exception:
            self._redis_client = None
            self.news_filter.redis_client = None
            logger.info("Không phát hiện Redis daemon (127.0.0.1:6379), hệ thống tự động chạy chế độ Standalone In-Memory & SQLite.")

        # 2. Khởi tạo SQLite Store (WAL Mode) & Liên kết Web API Orchestrator
        try:
            await sqlite_store.initialize()
            import src.api.server as api_server
            api_server.orchestrator_instance = self
            logger.info("Khởi tạo SQLite Store và liên kết Web API Control Center thành công.")
        except Exception as e:
            logger.warning(f"Lỗi khởi tạo SQLite Store / Web API: {e}")

        # 3. Nạp trước lịch tin tức ForexFactory
        try:
            await self.news_filter.get_economic_calendar()
            logger.info("Đã nạp lịch kinh tế ForexFactory thành công.")
        except Exception as e:
            logger.warning(f"Lỗi nạp tin tức ForexFactory: {e}")

        total_combined_equity = 0.0
        active_symbols = []

        # 3. Khởi động nhánh Crypto nếu được kích hoạt
        if self.enable_crypto:
            logger.info("Khởi tạo thị trường Crypto (Binance Futures)...")
            await self.crypto_ingestion.warm_up_all()
            reconcile_res = await self.crypto_reconciler.reconcile()
            if reconcile_res.get("issues"):
                await self.alert_bot.notify_reconciliation_desync(reconcile_res["issues"])

            crypto_acc = await self.crypto_executor.get_account_info()
            crypto_equity = crypto_acc.get("total_wallet_balance", 10000.0)
            self.crypto_risk_manager.reset_daily_metrics_if_new_day(crypto_equity)
            total_combined_equity += crypto_equity
            active_symbols.extend(self.crypto_symbols)
            logger.info(f"Crypto Equity khả dụng: ${crypto_equity:,.2f}")

        # 4. Khởi động nhánh Vàng MT5 nếu được kích hoạt
        if self.enable_gold:
            logger.info("Khởi tạo thị trường Vàng (MetaTrader 5 Demo)...")
            if self.gold_feed.connect():
                await self.gold_feed.warm_up()
                gold_rec = await self.gold_reconciler.reconcile()
                if gold_rec.issues:
                    await self.alert_bot.notify_reconciliation_desync(gold_rec.issues)

                gold_acc = self.gold_executor.get_account_info()
                gold_equity = gold_acc["equity"]
                total_combined_equity += gold_equity
                active_symbols.append(self.gold_symbol)
                logger.info(f"MT5 Gold Equity khả dụng: ${gold_equity:,.2f}")
            else:
                logger.error("Không thể kết nối MT5 Terminal. Tạm thời vô hiệu hóa nhánh Vàng.")
                self.enable_gold = False

        # 5. Phát thông báo Startup tổng hợp
        mode_str = f"Crypto ({'Testnet' if self.is_crypto_testnet else 'Live'}) + Gold (MT5 Demo)"
        await self.alert_bot.notify_startup(
            mode=mode_str,
            symbols=active_symbols,
            equity=total_combined_equity,
        )

    async def handle_crypto_bar_close(self, symbol: str, kline_info: Dict[str, Any], df_candle: pd.DataFrame):
        """Xử lý tín hiệu khi nến 4H của đồng Crypto đóng hoàn toàn."""
        bar_close_time = datetime.fromtimestamp(kline_info["close_time"] / 1000.0, tz=timezone.utc)
        current_close = kline_info["close"]
        logger.info(f"[{symbol}] Nến 4H đóng tại ${current_close:,.4f} lúc {bar_close_time.strftime('%Y-%m-%d %H:%M:%S UTC')}")

        acc_info = await self.crypto_executor.get_account_info()
        current_equity = acc_info.get("total_wallet_balance", 10000.0)
        self.crypto_risk_manager.reset_daily_metrics_if_new_day(current_equity, bar_close_time)

        df_combined = self.crypto_ingestion.get_combined_dataframe(symbol)
        if df_combined.empty or len(df_combined) < 25:
            return

        signals_df = self.crypto_strategy.generate_signals(df_combined)
        latest_bar = signals_df.iloc[-1]

        signal_val = latest_bar.get("signal", SignalType.HOLD.value)
        exit_long = bool(latest_bar.get("exit_long", False))
        exit_short = bool(latest_bar.get("exit_short", False))
        atr_val = float(latest_bar.get("atr", 0.0))

        current_pos = self.crypto_reconciler.local_positions.get(symbol)

        # Thoát lệnh Crypto
        if current_pos:
            pos_side = current_pos["side"].upper()
            should_exit = False
            exit_reason = ""
            if pos_side == "BUY" and exit_long:
                should_exit = True
                exit_reason = "Tín hiệu Exit Long Donchian 10"
            elif pos_side == "SELL" and exit_short:
                should_exit = True
                exit_reason = "Tín hiệu Exit Short Donchian 10"

            if should_exit:
                close_res = await self.crypto_executor.close_position_market(symbol)
                if close_res.get("success"):
                    entry_p = current_pos.get("entry_price", current_close)
                    units = current_pos.get("units", 0.0)
                    pnl = (current_close - entry_p) * units if pos_side == "BUY" else (entry_p - current_close) * units
                    self.crypto_risk_manager.record_closed_trade_pnl(pnl, current_equity)
                    await self.alert_bot.notify_order_closed(
                        symbol=symbol,
                        side=pos_side,
                        exit_price=current_close,
                        pnl=pnl,
                        reason=exit_reason,
                    )
                    tracking_st = self.crypto_tracking_states.pop(symbol, {})
                    init_sl = float(tracking_st.get("initial_sl", current_pos.get("stop_loss_price", entry_p * 0.97)))
                    init_r = abs(entry_p - init_sl)
                    r_m = (current_close - entry_p) / init_r if pos_side == "BUY" else (entry_p - current_close) / init_r if init_r > 0 else 0.0

                    await sqlite_store.record_closed_trade(
                        market="CRYPTO",
                        symbol=symbol,
                        side=pos_side,
                        entry_time=tracking_st.get("entry_time", bar_close_time),
                        exit_time=bar_close_time,
                        entry_price=entry_p,
                        exit_price=current_close,
                        size=units,
                        gross_pnl=pnl,
                        fee_or_spread=entry_p * units * 0.0005 * 2,
                        funding_or_swap=0.0,
                        net_pnl=pnl,
                        r_multiple=round(r_m, 2),
                        is_pyramid=bool(tracking_st.get("is_pyramided", False)),
                        exit_reason=exit_reason,
                    )
                    await self.crypto_reconciler.reconcile()
                    return
            else:
                # Quản trị vị thế Alpha v3.6 nếu tiếp tục giữ (Breakeven, Pyramid, Chandelier)
                tracking_st = self.crypto_tracking_states.setdefault(symbol, {
                    "symbol": symbol,
                    "side": pos_side,
                    "entry_price": current_pos.get("entry_price", current_close),
                    "quantity": current_pos.get("units", 0.0),
                    "initial_sl": current_pos.get("stop_loss_price", current_close * 0.97),
                    "highest_high": float(kline_info.get("high", current_close)),
                    "lowest_low": float(kline_info.get("low", current_close)),
                    "current_sl": current_pos.get("stop_loss_price", 0.0),
                    "is_breakeven_moved": False,
                    "is_pyramided": False,
                })
                high_p = float(kline_info.get("high", current_close))
                low_p = float(kline_info.get("low", current_close))
                is_new_extreme = (current_close > tracking_st.get("highest_high", current_close)) if pos_side == "BUY" else (current_close < tracking_st.get("lowest_low", current_close))

                v36_actions = await self.crypto_executor.manage_position_v36(
                    symbol=symbol,
                    current_price=current_close,
                    high_price=high_p,
                    low_price=low_p,
                    atr=atr_val,
                    is_new_extreme_close=is_new_extreme,
                    tracking_state=tracking_st,
                )
                for act in v36_actions:
                    await self.alert_bot.notify_v36_action(act["action"], symbol, act)

        # Vào lệnh mới Crypto
        if signal_val in (SignalType.BUY.value, SignalType.SELL.value):
            target_side = "BUY" if signal_val == SignalType.BUY.value else "SELL"

            # Kiểm tra Hard News Filter (Chặn lệnh trước tin đỏ USD)
            is_blackout = await self.news_filter.is_news_blackout(datetime.now(timezone.utc))
            active_event = await self.news_filter.get_active_blackout_event(datetime.now(timezone.utc)) if is_blackout else None
            if is_blackout and active_event:
                logger.warning(f"[{symbol}] Tín hiệu {target_side} bị chặn bởi HARD NEWS FILTER ({active_event.title})")
                await self.alert_bot.discord.notify_news_blackout(
                    event_title=active_event.title,
                    country=active_event.country,
                    event_time=active_event.date_str,
                    window_str=f"-{settings.news_buffer_before_min}m đến +{settings.news_buffer_after_min}m",
                )
                return

            assessment = self.crypto_risk_manager.evaluate_order(
                symbol=symbol,
                side=target_side,
                current_price=current_close,
                atr=atr_val,
                account_equity=current_equity,
                open_positions=self.crypto_reconciler.local_positions,
            )
            if not assessment.allowed:
                logger.info(f"[{symbol}] Tín hiệu {target_side} bị Risk Manager từ chối: {assessment.reason}")
                return

            client_oid = self.crypto_executor.generate_client_order_id(
                symbol=symbol,
                side=target_side,
                timestamp=kline_info["close_time"] // 1000,
            )
            order_res = await self.crypto_executor.place_market_order_with_sl(
                symbol=symbol,
                side=target_side,
                quantity=assessment.position_size,
                stop_loss_price=assessment.stop_loss_price,
                client_order_id=client_oid,
            )
            if order_res.get("success"):
                self.crypto_tracking_states[symbol] = {
                    "symbol": symbol,
                    "side": target_side,
                    "entry_price": current_close,
                    "quantity": assessment.position_size,
                    "initial_sl": assessment.stop_loss_price,
                    "initial_r": abs(current_close - assessment.stop_loss_price),
                    "highest_high": float(kline_info.get("high", current_close)),
                    "lowest_low": float(kline_info.get("low", current_close)),
                    "current_sl": assessment.stop_loss_price,
                    "client_order_id": client_oid,
                    "is_breakeven_moved": False,
                    "is_pyramided": False,
                }
                await self.alert_bot.notify_order_opened(
                    symbol=symbol,
                    side=target_side,
                    price=current_close,
                    quantity=assessment.position_size,
                    stop_loss=assessment.stop_loss_price,
                    client_order_id=client_oid,
                )
                await self.crypto_reconciler.reconcile()

    async def handle_gold_bar_close(self, candle_dict: Dict[str, Any], df_candle: pd.DataFrame):
        """Xử lý tín hiệu khi nến 4H của Vàng (XAU/USD) đóng hoàn toàn."""
        closed_ts = candle_dict["timestamp"]
        current_close = candle_dict["close"]
        logger.info(f"[GOLD XAUUSD] Nến 4H đóng tại ${current_close:,.2f} lúc {closed_ts.strftime('%Y-%m-%d %H:%M:%S UTC')}")

        eval_df, signals_df = self.gold_strategy.generate_signals(df_candle)
        if signals_df.empty or len(signals_df) < 25:
            return

        latest_bar = signals_df.iloc[-1]
        sig = latest_bar.get("signal", "HOLD")
        exit_long = bool(latest_bar.get("exit_long", False))
        exit_short = bool(latest_bar.get("exit_short", False))
        atr_val = float(latest_bar.get("atr", 0.0))

        open_gold_positions = self.gold_executor.get_open_positions()
        current_pos = open_gold_positions[0] if open_gold_positions else None

        # Thoát lệnh Vàng nếu có tín hiệu đóng
        if current_pos:
            pos_side = current_pos["type"]
            ticket = current_pos["ticket"]
            should_exit = False
            exit_reason = ""
            if pos_side == "BUY" and exit_long:
                should_exit = True
                exit_reason = "Tín hiệu Exit Long Donchian 10 chu kỳ"
            elif pos_side == "SELL" and exit_short:
                should_exit = True
                exit_reason = "Tín hiệu Exit Short Donchian 10 chu kỳ"

            if should_exit:
                close_res = await self.gold_executor.close_position(ticket)
                if close_res.get("success"):
                    entry_p = current_pos.get("price_open", current_close)
                    pnl = float(current_pos.get("profit", 0.0))
                    # Nếu có vị thế pyramid kèm theo, đóng nốt vị thế pyramid
                    tracking_st = self.gold_tracking_states.pop(ticket, {})
                    for pyr_k in ("pyramid_ticket", "pyramid_ticket_1", "pyramid_ticket_2"):
                        pyr_tick = tracking_st.get(pyr_k)
                        if pyr_tick:
                            await self.gold_executor.close_position(pyr_tick)

                    await self.alert_bot.notify_order_closed(
                        symbol="XAUUSD",
                        side=pos_side,
                        exit_price=current_close,
                        pnl=pnl,
                        reason=exit_reason,
                    )
                    init_sl = float(tracking_st.get("initial_sl", current_pos.get("sl", entry_p - atr_val * 3.0)))
                    init_r = abs(entry_p - init_sl)
                    r_m = (current_close - entry_p) / init_r if pos_side == "BUY" else (entry_p - current_close) / init_r if init_r > 0 else 0.0

                    await sqlite_store.record_closed_trade(
                        market="GOLD",
                        symbol="XAUUSD",
                        side=pos_side,
                        entry_time=tracking_st.get("entry_time", closed_ts),
                        exit_time=closed_ts,
                        entry_price=entry_p,
                        exit_price=current_close,
                        size=float(current_pos.get("volume", 0.01)),
                        gross_pnl=pnl,
                        fee_or_spread=0.25 * float(current_pos.get("volume", 0.01)) * 100.0,
                        funding_or_swap=0.0,
                        net_pnl=pnl,
                        r_multiple=round(r_m, 2),
                        is_pyramid=bool(tracking_st.get("is_pyramided", False)),
                        exit_reason=exit_reason,
                    )
                    await self.gold_reconciler.reconcile()
                    return
            else:
                # Quản trị vị thế Alpha v3.6 nếu tiếp tục giữ (Breakeven, Pyramid, Chandelier)
                tracking_st = self.gold_tracking_states.setdefault(ticket, {
                    "ticket": ticket,
                    "symbol": "XAUUSD",
                    "side": pos_side,
                    "entry_price": current_pos.get("price_open", current_close),
                    "initial_sl": current_pos.get("sl", current_close - atr_val * 3.0),
                    "highest_high": float(candle_dict.get("high", current_close)),
                    "lowest_low": float(candle_dict.get("low", current_close)),
                    "current_sl": current_pos.get("sl", 0.0),
                    "is_breakeven_moved": False,
                    "is_pyramided": False,
                })
                high_p = float(candle_dict.get("high", current_close))
                low_p = float(candle_dict.get("low", current_close))
                is_new_extreme = (current_close > tracking_st.get("highest_high", current_close)) if pos_side == "BUY" else (current_close < tracking_st.get("lowest_low", current_close))

                v36_actions = await self.gold_executor.manage_position_v36(
                    position_dict=current_pos,
                    current_price=current_close,
                    high_price=high_p,
                    low_price=low_p,
                    atr=atr_val,
                    is_new_extreme_close=is_new_extreme,
                    tracking_state=tracking_st,
                )
                for act in v36_actions:
                    await self.alert_bot.notify_v36_action(act["action"], "XAUUSD", act)

        # Vào lệnh mới Vàng
        if current_pos is None and sig in ("BUY", "SELL"):
            # Kiểm tra Hard News Filter (Chặn lệnh trước tin đỏ USD)
            is_blackout = await self.news_filter.is_news_blackout(datetime.now(timezone.utc))
            active_event = await self.news_filter.get_active_blackout_event(datetime.now(timezone.utc)) if is_blackout else None
            if is_blackout and active_event:
                logger.warning(f"[GOLD XAUUSD] Tín hiệu {sig} bị chặn bởi HARD NEWS FILTER ({active_event.title})")
                await self.alert_bot.discord.notify_news_blackout(
                    event_title=active_event.title,
                    country=active_event.country,
                    event_time=active_event.date_str,
                    window_str=f"-{settings.news_buffer_before_min}m đến +{settings.news_buffer_after_min}m",
                )
                return

            sl_dist = atr_val * 3.0 if atr_val > 0 else (current_close * 0.01)
            stop_loss = current_close - sl_dist if sig == "BUY" else current_close + sl_dist

            order_res = await self.gold_executor.open_market_order_with_sl(
                side=sig,
                stop_loss_price=stop_loss,
            )
            if order_res.get("success"):
                t = order_res.get("ticket", 0)
                if t:
                    self.gold_tracking_states[t] = {
                        "ticket": t,
                        "symbol": "XAUUSD",
                        "side": sig,
                        "entry_price": order_res.get("price", current_close),
                        "initial_sl": stop_loss,
                        "initial_r": abs(current_close - stop_loss),
                        "highest_high": float(candle_dict.get("high", current_close)),
                        "lowest_low": float(candle_dict.get("low", current_close)),
                        "current_sl": stop_loss,
                        "is_breakeven_moved": False,
                        "is_pyramided": False,
                    }
                await self.alert_bot.notify_order_opened(
                    symbol="XAUUSD",
                    side=sig,
                    price=order_res.get("price", current_close),
                    quantity=order_res.get("volume", 0.01),
                    stop_loss=stop_loss,
                    client_order_id=order_res.get("comment", ""),
                )
                await self.gold_reconciler.reconcile()

    async def _periodic_reconciliation_loop(self):
        """Đối soát trạng thái cho cả Binance và MT5 định kỳ 60 giây."""
        while self._running:
            try:
                await asyncio.sleep(settings.state_reconciliation_interval_sec)
                if self.enable_crypto:
                    crypto_res = await self.crypto_reconciler.reconcile()
                    if crypto_res.get("issues"):
                        await self.alert_bot.notify_reconciliation_desync(crypto_res["issues"])

                if self.enable_gold:
                    gold_res = await self.gold_reconciler.reconcile()
                    if gold_res.issues:
                        await self.alert_bot.notify_reconciliation_desync(gold_res.issues)
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Lỗi trong vòng lặp đối soát định kỳ: {e}")

    async def _periodic_news_refresh_loop(self):
        """Cập nhật lịch tin tức kinh tế mỗi 4 tiếng."""
        while self._running:
            try:
                await asyncio.sleep(settings.news_cache_ttl_sec)
                await self.news_filter.get_economic_calendar()
                logger.info("Đã cập nhật mới lịch kinh tế ForexFactory.")
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Lỗi cập nhật lịch kinh tế: {e}")

    async def _kill_switch_watcher_loop(self):
        """Lắng nghe tín hiệu ngắt mạch khẩn cấp toàn hệ thống qua cờ file hoặc Redis."""
        flag_path = Path("data/kill_switch.flag")
        while self._running:
            try:
                await asyncio.sleep(2.0)
                # 1. Kiểm tra cờ file cục bộ (Hỗ trợ Standalone không cần Redis)
                if flag_path.exists():
                    logger.critical("NHẬN TÍN HIỆU KILL-SWITCH TỪ CỜ FILE! ĐÓNG SẠCH TOÀN BỘ VỊ THẾ TRÊN CẢ CRYPTO VÀ MT5...")
                    try:
                        flag_path.unlink()
                    except Exception:
                        pass
                    if self.enable_crypto:
                        await self.crypto_executor.emergency_kill_switch_close_all()
                    if self.enable_gold:
                        await self.gold_executor.emergency_close_all_gold()

                    await self.alert_bot.notify_kill_switch("Kích hoạt khẩn cấp qua file cờ data/kill_switch.flag")
                    self.stop()
                    break

                # 2. Kiểm tra qua Redis (nếu Redis khả dụng)
                if self._redis_client:
                    val = await self._redis_client.get("system:kill_switch")
                    if val and val.decode("utf-8").lower() in ("true", "1", "yes"):
                        logger.critical("NHẬN TÍN HIỆU KILL-SWITCH QUA REDIS! ĐÓNG SẠCH TOÀN BỘ VỊ THẾ TRÊN CẢ CRYPTO VÀ MT5...")
                        if self.enable_crypto:
                            await self.crypto_executor.emergency_kill_switch_close_all()
                        if self.enable_gold:
                            await self.gold_executor.emergency_close_all_gold()

                        await self.alert_bot.notify_kill_switch("Kích hoạt khẩn cấp qua Redis system:kill_switch")
                        await self._redis_client.set("system:kill_switch", "false")
                        self.stop()
                        break
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.debug(f"Kill-Switch watcher: {e}")
                await asyncio.sleep(5.0)

    async def _daily_summary_loop(self):
        """Báo cáo tổng kết hiệu suất 24h lúc 00:05 UTC."""
        while self._running:
            try:
                now = datetime.now(timezone.utc)
                target = datetime.combine(now.date(), time(0, 5, 0), tzinfo=timezone.utc)
                if now >= target:
                    target = target + timedelta(days=1)
                wait_sec = max(1.0, (target - now).total_seconds())
                await asyncio.sleep(wait_sec)

                total_equity = 0.0
                total_pos_count = 0

                if self.enable_crypto:
                    c_acc = await self.crypto_executor.get_account_info()
                    total_equity += c_acc.get("total_wallet_balance", 0.0)
                    total_pos_count += len(self.crypto_reconciler.local_positions)

                if self.enable_gold:
                    g_acc = self.gold_executor.get_account_info()
                    total_equity += g_acc["equity"]
                    total_pos_count += len(self.gold_executor.get_open_positions())

                daily_pnl = self.crypto_risk_manager._daily_realized_pnl

                await self.alert_bot.notify_daily_summary(
                    date_str=datetime.now(timezone.utc).strftime("%Y-%m-%d"),
                    equity=total_equity,
                    daily_pnl=daily_pnl,
                    open_positions_count=total_pos_count,
                )
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Lỗi gửi báo cáo Daily Summary: {e}")
                await asyncio.sleep(60)

    async def _take_equity_snapshot(self) -> None:
        """Ghi nhận snapshot vốn hợp nhất vào SQLite."""
        try:
            crypto_eq = 0.0
            crypto_u_pnl = 0.0
            pos_cnt = 0

            if self.enable_crypto and hasattr(self, "crypto_executor"):
                try:
                    c_bal = await self.crypto_executor.get_account_balance()
                    crypto_eq = c_bal.get("equity", 10000.0)
                    c_pos = await self.crypto_executor.get_open_positions()
                    crypto_u_pnl = sum(p.get("unrealized_profit", 0.0) for p in c_pos)
                    pos_cnt += len(c_pos)
                except Exception:
                    pass

            gold_eq = 0.0
            gold_u_pnl = 0.0
            if self.enable_gold and hasattr(self, "gold_executor"):
                try:
                    g_acc = self.gold_executor.get_account_info()
                    gold_eq = g_acc.get("equity", 5000.0)
                    g_bal = g_acc.get("balance", 5000.0)
                    gold_u_pnl = gold_eq - g_bal
                    g_pos = self.gold_executor.get_open_positions()
                    pos_cnt += len(g_pos)
                except Exception:
                    pass

            total_eq = crypto_eq + gold_eq
            total_u_pnl = crypto_u_pnl + gold_u_pnl

            await sqlite_store.record_equity_snapshot(
                total_equity=total_eq,
                crypto_equity=crypto_eq,
                gold_equity=gold_eq,
                unrealized_pnl=total_u_pnl,
                open_positions_count=pos_cnt,
            )
        except Exception as e:
            logger.warning(f"Lỗi ghi nhận snapshot vốn vào SQLite: {e}")

    async def _periodic_equity_snapshot_loop(self):
        """Ghi nhận snapshot đường cong vốn định kỳ mỗi 15 phút (900 giây)."""
        while self._running:
            try:
                await self._take_equity_snapshot()
                await asyncio.sleep(900.0)  # 15 phút
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Lỗi trong vòng lặp snapshot vốn định kỳ: {e}")
                await asyncio.sleep(60.0)

    async def _update_signal_radar_once(self):
        """Cập nhật dữ liệu Signal Radar từ bộ đệm in-memory (không gọi API mạng)."""
        try:
            from src.api.signal_radar import signal_radar_scanner

            now_utc = datetime.now(timezone.utc)
            is_blackout = False
            if hasattr(self, "news_filter") and self.news_filter._events:
                is_blackout = await self.news_filter.is_news_blackout(now_utc)

            crypto_pos_list = list(self.crypto_reconciler.local_positions.values()) if hasattr(self, "crypto_reconciler") else []
            gold_pos_list = list(self.gold_reconciler.local_positions.values()) if hasattr(self, "gold_reconciler") else []

            # Tính đòn bẩy Crypto ước lượng từ vị thế local
            crypto_lev = 0.0
            if crypto_pos_list and hasattr(self, "crypto_risk_manager"):
                eq = getattr(self.crypto_risk_manager, "current_equity", 7500.0) or 7500.0
                notional = 0.0
                for p in crypto_pos_list:
                    sym = p.get("symbol", "")
                    sz = abs(float(p.get("quantity", p.get("position_amt", 0.0))))
                    px = float(self.crypto_ingestion.latest_prices.get(sym, p.get("entry_price", 0.0)))
                    notional += sz * px
                crypto_lev = notional / eq if eq > 0 else 0.0

            signal_radar_scanner.scan_all(
                crypto_buffers_4h=self.crypto_ingestion.buffer_4h if self.enable_crypto else {},
                crypto_buffers_1d=self.crypto_ingestion.buffer_1d if self.enable_crypto else {},
                crypto_prices=self.crypto_ingestion.latest_prices if self.enable_crypto else {},
                gold_buffer_4h=self.gold_feed.buffer_4h if self.enable_gold else None,
                gold_buffer_1d=self.gold_feed.buffer_1d if self.enable_gold else None,
                gold_price=self.gold_feed.latest_price if self.enable_gold else None,
                open_crypto_positions=crypto_pos_list,
                open_gold_positions=gold_pos_list,
                enable_crypto=self.enable_crypto,
                enable_gold=self.enable_gold,
                is_news_blackout=is_blackout,
                crypto_leverage=crypto_lev,
            )
        except Exception as e:
            logger.debug(f"Lỗi cập nhật Signal Radar: {e}")

    async def _periodic_signal_radar_loop(self):
        """Vòng lặp cập nhật Signal Radar mỗi 3 giây."""
        while self._running:
            await self._update_signal_radar_once()
            await asyncio.sleep(3.0)

    async def start(self):
        """Khởi động toàn bộ luồng đa thị trường."""
        self._running = True
        await self.initialize()
        await self._update_signal_radar_once()

        self._background_tasks = [
            asyncio.create_task(self._periodic_reconciliation_loop()),
            asyncio.create_task(self._periodic_news_refresh_loop()),
            asyncio.create_task(self._kill_switch_watcher_loop()),
            asyncio.create_task(self._daily_summary_loop()),
            asyncio.create_task(self._periodic_equity_snapshot_loop()),
            asyncio.create_task(self._periodic_signal_radar_loop()),
        ]

        # Khởi động Web UI Control Center Server (nếu được kích hoạt)
        if getattr(settings, "enable_web_ui", True):
            try:
                import uvicorn
                from src.api.server import app as api_app
                config = uvicorn.Config(
                    app=api_app,
                    host="0.0.0.0",
                    port=settings.web_ui_port,
                    log_level="warning",
                    access_log=False,
                )
                web_server = uvicorn.Server(config)
                web_task = asyncio.create_task(web_server.serve())
                self._background_tasks.append(web_task)
                logger.info(f"🚀 [CONTROL CENTER] Web UI đã khởi động tại: http://localhost:{settings.web_ui_port}")
            except Exception as e:
                logger.critical(f"⚠️ Không thể khởi động Web UI: {e}. Bot tiếp tục giao dịch bình thường!")

        logger.info("Tất cả tác vụ ngầm đã khởi động. Bắt đầu lắng nghe dữ liệu thị trường...")
        tasks = []
        if self.enable_crypto:
            tasks.append(self.crypto_ingestion.start())
        if self.enable_gold:
            tasks.append(self.gold_feed.start())

        try:
            await asyncio.gather(*tasks)
        except asyncio.CancelledError:
            logger.info("Hệ thống nhận tín hiệu dừng.")

    def stop(self):
        """Dừng hệ thống nhẹ nhàng."""
        self._running = False
        if self.enable_crypto:
            self.crypto_ingestion._running = False
        if self.enable_gold:
            self.gold_feed.stop()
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
            pass

    try:
        await orchestrator.start()
    except KeyboardInterrupt:
        logger.info("Nhận tín hiệu dừng từ bàn phím (Ctrl+C). Đang tắt...")
        orchestrator.stop()
    finally:
        if orchestrator.enable_crypto:
            await orchestrator.crypto_executor.close()
        if orchestrator.enable_gold:
            orchestrator.gold_feed.stop()
        logger.info("Hệ thống Paper Trading đã tắt an toàn.")

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
