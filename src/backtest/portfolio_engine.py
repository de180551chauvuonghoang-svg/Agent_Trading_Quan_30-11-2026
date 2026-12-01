from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import List, Optional, Dict, Any, Tuple
import pandas as pd
import numpy as np
from src.core.logging import logger
from src.risk.portfolio_risk_manager import PortfolioRiskManager

@dataclass
class PortfolioTradeRecord:
    entry_time: datetime
    exit_time: datetime
    symbol: str
    side: str
    entry_price: float
    exit_price: float
    units: float
    gross_pnl: float
    fee_paid: float
    funding_paid: float
    net_pnl: float
    net_pnl_pct: float
    exit_reason: str
    is_pyramid: bool = False

@dataclass
class AssetPerformance:
    symbol: str
    total_trades: int
    winning_trades: int
    losing_trades: int
    win_rate_pct: float
    net_pnl: float
    profit_factor: float
    fees_paid: float
    funding_paid: float

@dataclass
class PortfolioMetrics:
    initial_capital: float
    final_equity: float
    net_profit: float
    total_return_pct: float
    cagr_pct: float
    sharpe_ratio: float
    sortino_ratio: float
    max_drawdown_pct: float
    calmar_ratio: float
    total_trades: int
    winning_trades: int
    losing_trades: int
    win_rate_pct: float
    profit_factor: float
    avg_trade_pnl: float
    payoff_ratio: float
    total_fees_paid: float
    total_funding_paid: float
    asset_breakdown: Dict[str, AssetPerformance] = field(default_factory=dict)
    pyramid_trades_count: int = 0

class MultiAssetPortfolioBacktester:
    """
    Multi-Asset Event-Driven Portfolio Backtest Engine:
    - Đồng bộ hóa trục thời gian chung cho danh mục đa tài sản (BTC, ETH, SOL, BNB, XRP...).
    - Dùng chung 1 tài khoản vốn (Single Pool Capital), áp dụng Portfolio Risk Rules.
    - Mô phỏng chính xác chi phí: Taker Fee (0.05%), Slippage (0.03%), Funding Rate (0.01%/8h).
    - Khử hoàn toàn Look-Ahead Bias: Tín hiệu tại đóng nến t, khớp lệnh tại Open nến t+1.
    - Tất toán cưỡng bức nến cuối cùng (END_OF_DATA Mark-to-Market).
    - Đối soát kế toán 100%: Final Equity == Initial Capital + Sum(Net PnL).
    - Hỗ trợ Alpha v3.6 Upgrades (Breakeven + Risk-Free Pyramiding + Chandelier Trailing Stop).
    """
    def __init__(
        self,
        strategy_factory: Any,           # Hàm hoặc class tạo instance strategy cho từng asset
        risk_manager: PortfolioRiskManager,
        initial_capital: float = 10000.0,
        fee_rate: float = 0.0005,         # 0.05% Taker fee
        slippage_rate: float = 0.0003,     # 0.03% Slippage
        default_funding_rate_8h: float = 0.0001, # 0.01% mỗi 8h
        enable_pyramiding: bool = False,
        enable_chandelier: bool = False,
        pyramid_r_threshold: float = 1.5,
        pyramid_size_mult: float = 0.5,
        pyramid_atr_sl_mult: float = 2.5,
        chandelier_r_threshold: float = 3.0,
        chandelier_atr_mult: float = 2.0,
        enable_vol_circuit_breaker: bool = False,
        enable_microstructure_guards: bool = False,
        crypto_max_pyramids: int = 1,
        pyramid2_r_threshold: float = 2.5,
        pyramid2_size_mult: float = 0.25,
        pyramid2_atr_sl_mult: float = 2.0,
    ):
        self.strategy_factory = strategy_factory
        self.risk_manager = risk_manager
        self.initial_capital = initial_capital
        self.fee_rate = fee_rate
        self.slippage_rate = slippage_rate
        self.default_funding_rate_8h = default_funding_rate_8h
        self.enable_pyramiding = enable_pyramiding
        self.enable_chandelier = enable_chandelier
        self.pyramid_r_threshold = pyramid_r_threshold
        self.pyramid_size_mult = pyramid_size_mult
        self.pyramid_atr_sl_mult = pyramid_atr_sl_mult
        self.chandelier_r_threshold = chandelier_r_threshold
        self.chandelier_atr_mult = chandelier_atr_mult
        self.enable_vol_circuit_breaker = enable_vol_circuit_breaker
        self.enable_microstructure_guards = enable_microstructure_guards
        self.crypto_max_pyramids = crypto_max_pyramids
        self.pyramid2_r_threshold = pyramid2_r_threshold
        self.pyramid2_size_mult = pyramid2_size_mult
        self.pyramid2_atr_sl_mult = pyramid2_atr_sl_mult

    def run(
        self,
        data_dict: Dict[str, pd.DataFrame]
    ) -> Tuple[PortfolioMetrics, pd.DataFrame, List[PortfolioTradeRecord]]:
        # 1. Tính toán tín hiệu và chỉ báo cho từng tài sản
        prep_data: Dict[str, pd.DataFrame] = {}
        for symbol, df in data_dict.items():
            strategy = self.strategy_factory(symbol) if callable(self.strategy_factory) else self.strategy_factory
            prep_data[symbol] = strategy.generate_signals(df)

        # 2. Đồng bộ hóa trục thời gian chung (Intersection của các timestamps)
        common_index = None
        for symbol, df in prep_data.items():
            if common_index is None:
                common_index = df.index
            else:
                common_index = common_index.intersection(df.index)

        common_index = common_index.sort_values()
        logger.info(f"Đã đồng bộ {len(prep_data)} tài sản trên {len(common_index)} mốc thời gian chung.")

        # Reindex toàn bộ dữ liệu theo common_index
        aligned_data: Dict[str, pd.DataFrame] = {}
        vol_shock_map: Dict[str, pd.Series] = {}
        if self.enable_vol_circuit_breaker:
            from src.risk.microstructure_guards import compute_volatility_shock_series

        for symbol in prep_data:
            aligned_data[symbol] = prep_data[symbol].reindex(common_index)
            if self.enable_vol_circuit_breaker:
                vol_shock_map[symbol] = compute_volatility_shock_series(aligned_data[symbol])

        equity = self.initial_capital
        equity_curve: List[Dict[str, Any]] = []
        trades: List[PortfolioTradeRecord] = []
        open_positions: Dict[str, Dict[str, Any]] = {}

        total_fees_paid = 0.0
        total_funding_paid = 0.0

        timestamps = common_index

        for i in range(len(timestamps) - 1):
            ts = timestamps[i]
            next_ts = timestamps[i + 1]

            # Cập nhật ngày mới cho Portfolio Risk Manager
            self.risk_manager.reset_daily_metrics_if_new_day(current_equity=equity, now=ts)

            # -------------------------------------------------------------
            # A. TÍNH TOÁN FUNDING RATE (Chu kỳ 8H: 00:00, 08:00, 16:00 UTC)
            # -------------------------------------------------------------
            if ts.hour in (0, 8, 16) and len(open_positions) > 0:
                for symbol, pos in list(open_positions.items()):
                    curr_close = aligned_data[symbol]["close"].iloc[i]
                    # Funding cho vị thế gốc
                    pos_val = pos["units"] * curr_close
                    if pos["side"] == "BUY":
                        funding_cost = pos_val * self.default_funding_rate_8h
                    else:
                        funding_cost = -pos_val * self.default_funding_rate_8h

                    equity -= funding_cost
                    total_funding_paid += funding_cost
                    pos["accumulated_funding"] += funding_cost

                    # Funding cho các pyramid leg nếu có
                    for leg_key in ("pyramid_leg", "pyramid_leg_2"):
                        if pos.get(leg_key) is not None:
                            pyr = pos[leg_key]
                            pyr_val = pyr["units"] * curr_close
                            pyr_funding = (pyr_val * self.default_funding_rate_8h) if pos["side"] == "BUY" else (-pyr_val * self.default_funding_rate_8h)
                            equity -= pyr_funding
                            total_funding_paid += pyr_funding
                            pyr["accumulated_funding"] += pyr_funding

            # -------------------------------------------------------------
            # B. KIỂM TRA ĐÓNG / DỪNG LỖ VỊ THẾ HIỆN TẠI (Exit Check trên nến t+1)
            # -------------------------------------------------------------
            for symbol in list(open_positions.keys()):
                pos = open_positions[symbol]
                df_sym = aligned_data[symbol]

                next_open = df_sym["open"].iloc[i + 1]
                next_high = df_sym["high"].iloc[i + 1]
                next_low = df_sym["low"].iloc[i + 1]
                sig_i = df_sym["signal"].iloc[i]
                exit_long_i = df_sym["exit_long"].iloc[i] if "exit_long" in df_sym.columns else False
                exit_short_i = df_sym["exit_short"].iloc[i] if "exit_short" in df_sym.columns else False

                side = pos["side"]
                entry_price = pos["entry_price"]
                units = pos["units"]
                entry_fee = pos["entry_fee"]
                accumulated_funding = pos["accumulated_funding"]
                sl_price = pos.get("stop_loss_price")
                tp_price = pos.get("take_profit_price")

                exit_triggered = False
                exit_price = 0.0
                exit_reason = ""

                # Kiểm tra thoát lệnh vị thế gốc
                if side == "BUY":
                    if sl_price is not None and next_low <= sl_price:
                        exit_price = min(next_open, sl_price) * (1 - self.slippage_rate)
                        exit_triggered = True
                        exit_reason = "STOP_LOSS"
                    elif tp_price is not None and next_high >= tp_price:
                        exit_price = tp_price * (1 - self.slippage_rate)
                        exit_triggered = True
                        exit_reason = "TAKE_PROFIT"
                    elif exit_long_i:
                        exit_price = next_open * (1 - self.slippage_rate)
                        exit_triggered = True
                        exit_reason = "CHANNEL_EXIT"
                    elif sig_i == "SELL":
                        exit_price = next_open * (1 - self.slippage_rate)
                        exit_triggered = True
                        exit_reason = "REVERSAL"

                elif side == "SELL":
                    if sl_price is not None and next_high >= sl_price:
                        exit_price = max(next_open, sl_price) * (1 + self.slippage_rate)
                        exit_triggered = True
                        exit_reason = "STOP_LOSS"
                    elif tp_price is not None and next_low <= tp_price:
                        exit_price = tp_price * (1 + self.slippage_rate)
                        exit_triggered = True
                        exit_reason = "TAKE_PROFIT"
                    elif exit_short_i:
                        exit_price = next_open * (1 + self.slippage_rate)
                        exit_triggered = True
                        exit_reason = "CHANNEL_EXIT"
                    elif sig_i == "BUY":
                        exit_price = next_open * (1 + self.slippage_rate)
                        exit_triggered = True
                        exit_reason = "REVERSAL"

                # Thoát Pyramid leg (1 và 2) riêng lẻ nếu chỉ chạm SL của pyramid mà không chạm SL gốc
                for leg_key in ("pyramid_leg", "pyramid_leg_2"):
                    pyr = pos.get(leg_key)
                    if pyr is not None and not exit_triggered:
                        pyr_sl = pyr.get("stop_loss_price")
                        pyr_exit = False
                        pyr_exit_price = 0.0
                        if side == "BUY" and pyr_sl is not None and next_low <= pyr_sl:
                            pyr_exit = True
                            pyr_exit_price = min(next_open, pyr_sl) * (1 - self.slippage_rate)
                        elif side == "SELL" and pyr_sl is not None and next_high >= pyr_sl:
                            pyr_exit = True
                            pyr_exit_price = max(next_open, pyr_sl) * (1 + self.slippage_rate)

                        if pyr_exit:
                            p_units = pyr["units"]
                            p_fee = pyr_exit_price * p_units * self.fee_rate
                            total_fees_paid += (pyr["entry_fee"] + p_fee)
                            p_gross = (pyr_exit_price - pyr["entry_price"]) * p_units if side == "BUY" else (pyr["entry_price"] - pyr_exit_price) * p_units
                            p_net = p_gross - (pyr["entry_fee"] + p_fee) - pyr["accumulated_funding"]
                            equity += p_gross - p_fee
                            self.risk_manager.record_closed_trade_pnl(p_net, equity)
                            trades.append(PortfolioTradeRecord(
                                entry_time=pyr["entry_time"],
                                exit_time=next_ts,
                                symbol=symbol,
                                side=side,
                                entry_price=pyr["entry_price"],
                                exit_price=pyr_exit_price,
                                units=p_units,
                                gross_pnl=p_gross,
                                fee_paid=pyr["entry_fee"] + p_fee,
                                funding_paid=pyr["accumulated_funding"],
                                net_pnl=p_net,
                                net_pnl_pct=(p_net / (pyr["entry_price"] * p_units)) * 100.0,
                                exit_reason="PYRAMID_STOP_LOSS",
                                is_pyramid=True
                            ))
                            pos[leg_key] = None

                # Nếu vị thế gốc thoát -> Tất toán cả vị thế gốc và pyramid leg (nếu còn)
                if exit_triggered:
                    exit_fee = exit_price * units * self.fee_rate
                    total_fees_paid += (entry_fee + exit_fee)

                    if side == "BUY":
                        gross_pnl = (exit_price - entry_price) * units
                    else:
                        gross_pnl = (entry_price - exit_price) * units

                    net_pnl = gross_pnl - (entry_fee + exit_fee) - accumulated_funding
                    equity += gross_pnl - exit_fee

                    self.risk_manager.record_closed_trade_pnl(net_pnl, equity)

                    trades.append(PortfolioTradeRecord(
                        entry_time=pos["entry_time"],
                        exit_time=next_ts,
                        symbol=symbol,
                        side=side,
                        entry_price=entry_price,
                        exit_price=exit_price,
                        units=units,
                        gross_pnl=gross_pnl,
                        fee_paid=entry_fee + exit_fee,
                        funding_paid=accumulated_funding,
                        net_pnl=net_pnl,
                        net_pnl_pct=(net_pnl / (entry_price * units)) * 100.0,
                        exit_reason=exit_reason,
                        is_pyramid=False
                    ))

                    # Đóng nốt các pyramid leg nếu còn tồn tại
                    for leg_key in ("pyramid_leg", "pyramid_leg_2"):
                        if pos.get(leg_key) is not None:
                            pyr = pos[leg_key]
                            p_units = pyr["units"]
                            p_exit_fee = exit_price * p_units * self.fee_rate
                            total_fees_paid += (pyr["entry_fee"] + p_exit_fee)
                            p_gross = (exit_price - pyr["entry_price"]) * p_units if side == "BUY" else (pyr["entry_price"] - exit_price) * p_units
                            p_net = p_gross - (pyr["entry_fee"] + p_exit_fee) - pyr["accumulated_funding"]
                            equity += p_gross - p_exit_fee
                            self.risk_manager.record_closed_trade_pnl(p_net, equity)
                            trades.append(PortfolioTradeRecord(
                                entry_time=pyr["entry_time"],
                                exit_time=next_ts,
                                symbol=symbol,
                                side=side,
                                entry_price=pyr["entry_price"],
                                exit_price=exit_price,
                                units=p_units,
                                gross_pnl=p_gross,
                                fee_paid=pyr["entry_fee"] + p_exit_fee,
                                funding_paid=pyr["accumulated_funding"],
                                net_pnl=p_net,
                                net_pnl_pct=(p_net / (pyr["entry_price"] * p_units)) * 100.0,
                                exit_reason=exit_reason,
                                is_pyramid=True
                            ))

                    del open_positions[symbol]

            # -------------------------------------------------------------
            # C. KHỚP LỆNH PYRAMIDING PENDING (Thực thi tại Open nến t+1)
            # -------------------------------------------------------------
            for symbol, pos in list(open_positions.items()):
                if pos.get("pending_pyramid") and pos.get("pyramid_leg") is None:
                    df_sym = aligned_data[symbol]
                    next_open = df_sym["open"].iloc[i + 1]
                    pyr_units = pos["units"] * self.pyramid_size_mult
                    pyr_notional = pyr_units * next_open

                    current_notional = sum(
                        (p["units"] + (p["pyramid_leg"]["units"] if p.get("pyramid_leg") else 0.0))
                        * p.get("current_price", p["entry_price"])
                        for p in open_positions.values()
                    )

                    # Kiểm tra trần Max Portfolio Leverage (3.5x)
                    if (current_notional + pyr_notional) / max(equity, 1.0) <= self.risk_manager.max_portfolio_leverage:
                        side = pos["side"]
                        if side == "BUY":
                            pyr_exec_price = next_open * (1 + self.slippage_rate)
                            atr_i = df_sym["atr"].iloc[i]
                            pyr_sl = pyr_exec_price - self.pyramid_atr_sl_mult * atr_i
                        else:
                            pyr_exec_price = next_open * (1 - self.slippage_rate)
                            atr_i = df_sym["atr"].iloc[i]
                            pyr_sl = pyr_exec_price + self.pyramid_atr_sl_mult * atr_i

                        pyr_entry_fee = pyr_exec_price * pyr_units * self.fee_rate
                        equity -= pyr_entry_fee

                        pos["pyramid_leg"] = {
                            "entry_time": next_ts,
                            "entry_price": pyr_exec_price,
                            "units": pyr_units,
                            "entry_fee": pyr_entry_fee,
                            "accumulated_funding": 0.0,
                            "stop_loss_price": pyr_sl,
                            "initial_risk_dist": abs(pyr_exec_price - pyr_sl)
                        }
                        pos["pyramid_count"] = 1
                    pos["pending_pyramid"] = False

                if pos.get("pending_pyramid_2") and pos.get("pyramid_leg_2") is None:
                    df_sym = aligned_data[symbol]
                    next_open = df_sym["open"].iloc[i + 1]
                    pyr2_units = pos["units"] * self.pyramid2_size_mult
                    pyr2_notional = pyr2_units * next_open
                    current_notional = sum(
                        (
                            p["units"]
                            + (p["pyramid_leg"]["units"] if p.get("pyramid_leg") else 0.0)
                            + (p["pyramid_leg_2"]["units"] if p.get("pyramid_leg_2") else 0.0)
                        )
                        * p.get("current_price", p["entry_price"])
                        for p in open_positions.values()
                    )
                    if (current_notional + pyr2_notional) / max(equity, 1.0) <= self.risk_manager.max_portfolio_leverage:
                        side = pos["side"]
                        atr_i = df_sym["atr"].iloc[i]
                        if side == "BUY":
                            pyr2_exec_price = next_open * (1 + self.slippage_rate)
                            pyr2_sl = pyr2_exec_price - self.pyramid2_atr_sl_mult * atr_i
                        else:
                            pyr2_exec_price = next_open * (1 - self.slippage_rate)
                            pyr2_sl = pyr2_exec_price + self.pyramid2_atr_sl_mult * atr_i
                        pyr2_entry_fee = pyr2_exec_price * pyr2_units * self.fee_rate
                        equity -= pyr2_entry_fee
                        pos["pyramid_leg_2"] = {
                            "entry_time": next_ts,
                            "entry_price": pyr2_exec_price,
                            "units": pyr2_units,
                            "entry_fee": pyr2_entry_fee,
                            "accumulated_funding": 0.0,
                            "stop_loss_price": pyr2_sl,
                            "initial_risk_dist": abs(pyr2_exec_price - pyr2_sl),
                        }
                        pos["pyramid_count"] = 2
                    pos["pending_pyramid_2"] = False

            # -------------------------------------------------------------
            # D. KIỂM TRA MỞ VỊ THẾ MỚI (Entry Check ở nến t, khớp ở t+1)
            # -------------------------------------------------------------
            if i > 50:
                for symbol in aligned_data:
                    if symbol in open_positions:
                        continue

                    df_sym = aligned_data[symbol]
                    sig = df_sym["signal"].iloc[i]
                    atr = df_sym["atr"].iloc[i]
                    close_p = df_sym["close"].iloc[i]

                    if sig in ("BUY", "SELL") and not np.isnan(atr) and atr > 0:
                        if self.enable_vol_circuit_breaker and vol_shock_map[symbol].iloc[i]:
                            continue

                        assessment = self.risk_manager.evaluate_order(
                            symbol=symbol,
                            side=sig,
                            current_price=close_p,
                            atr=atr,
                            account_equity=equity,
                            open_positions=open_positions
                        )

                        if assessment.allowed and assessment.position_size > 0:
                            units = assessment.position_size
                            next_open = df_sym["open"].iloc[i + 1]

                            if sig == "BUY":
                                exec_price = next_open * (1 + self.slippage_rate)
                            else:
                                exec_price = next_open * (1 - self.slippage_rate)

                            entry_fee = exec_price * units * self.fee_rate
                            equity -= entry_fee

                            open_positions[symbol] = {
                                "entry_time": next_ts,
                                "side": sig,
                                "entry_price": exec_price,
                                "units": units,
                                "entry_fee": entry_fee,
                                "accumulated_funding": 0.0,
                                "initial_stop_loss": assessment.stop_loss_price,
                                "stop_loss_price": assessment.stop_loss_price,
                                "take_profit_price": assessment.take_profit_price,
                                "current_price": exec_price,
                                "initial_risk_dist": abs(exec_price - assessment.stop_loss_price),
                                "highest_price": exec_price,
                                "lowest_price": exec_price,
                                "prev_highest_close": exec_price,
                                "prev_lowest_close": exec_price,
                                "is_breakeven_moved": False,
                                "is_chandelier_active": False,
                                "pyramid_leg": None,
                                "pyramid_count": 0,
                                "pending_pyramid": False,
                            }

            # -------------------------------------------------------------
            # E. CẬP NHẬT ALPHA V3.6: BREAKEVEN, PYRAMIDING & CHANDELIER STOP
            # -------------------------------------------------------------
            for symbol, pos in open_positions.items():
                df_sym = aligned_data[symbol]
                bar_h = df_sym["high"].iloc[i]
                bar_l = df_sym["low"].iloc[i]
                bar_c = df_sym["close"].iloc[i]
                atr_i = df_sym["atr"].iloc[i]

                pos["highest_price"] = max(pos.get("highest_price", pos["entry_price"]), bar_h)
                pos["lowest_price"] = min(pos.get("lowest_price", pos["entry_price"]), bar_l)

                r_dist = pos["initial_risk_dist"]

                # 1. Step A: Tự động dời Stop Loss về Breakeven (+ phí) khi đạt >= +1.5R
                if self.enable_pyramiding and not pos["is_breakeven_moved"] and r_dist > 0:
                    r_gain = (bar_c - pos["entry_price"]) / r_dist if pos["side"] == "BUY" else (pos["entry_price"] - bar_c) / r_dist
                    if r_gain >= self.pyramid_r_threshold:
                        pos["is_breakeven_moved"] = True
                        if pos["side"] == "BUY":
                            be_sl = pos["entry_price"] * (1.0 + 2.0 * (self.fee_rate + self.slippage_rate))
                            pos["stop_loss_price"] = max(pos["stop_loss_price"], be_sl)
                        else:
                            be_sl = pos["entry_price"] * (1.0 - 2.0 * (self.fee_rate + self.slippage_rate))
                            pos["stop_loss_price"] = min(pos["stop_loss_price"], be_sl)

                # 2. Step B: Trigger nhồi lệnh Pyramiding khi đóng nến vượt đỉnh/đáy mới
                if (
                    self.enable_pyramiding
                    and self.crypto_max_pyramids >= 1
                    and pos["is_breakeven_moved"]
                    and pos.get("pyramid_count", 0) == 0
                    and pos.get("pyramid_leg") is None
                    and not pos.get("pending_pyramid", False)
                ):
                    if pos["side"] == "BUY":
                        if bar_c > pos.get("prev_highest_close", pos["entry_price"]):
                            pos["pending_pyramid"] = True
                    else:
                        if bar_c < pos.get("prev_lowest_close", pos["entry_price"]):
                            pos["pending_pyramid"] = True

                # 2b. Step B2: Trigger nhồi lệnh Tầng 2 (+2.5R, 25% lot) nếu crypto_max_pyramids >= 2
                if (
                    self.enable_pyramiding
                    and self.crypto_max_pyramids >= 2
                    and pos.get("pyramid_count", 0) == 1
                    and pos.get("pyramid_leg_2") is None
                    and not pos.get("pending_pyramid_2", False)
                    and r_dist > 0
                ):
                    r_gain2 = (bar_c - pos["entry_price"]) / r_dist if pos["side"] == "BUY" else (pos["entry_price"] - bar_c) / r_dist
                    if r_gain2 >= self.pyramid2_r_threshold:
                        # Dời SL Tầng 1 về Breakeven (+ phí) trước khi nhồi Tầng 2
                        if pos.get("pyramid_leg") is not None:
                            p1 = pos["pyramid_leg"]
                            if pos["side"] == "BUY":
                                p1["stop_loss_price"] = max(p1["stop_loss_price"], p1["entry_price"] * (1.0 + 2.0 * (self.fee_rate + self.slippage_rate)))
                            else:
                                p1["stop_loss_price"] = min(p1["stop_loss_price"], p1["entry_price"] * (1.0 - 2.0 * (self.fee_rate + self.slippage_rate)))
                        if (pos["side"] == "BUY" and bar_c > pos.get("prev_highest_close", pos["entry_price"])) or (
                            pos["side"] == "SELL" and bar_c < pos.get("prev_lowest_close", pos["entry_price"])
                        ):
                            pos["pending_pyramid_2"] = True

                pos["prev_highest_close"] = max(pos.get("prev_highest_close", pos["entry_price"]), bar_c)
                pos["prev_lowest_close"] = min(pos.get("prev_lowest_close", pos["entry_price"]), bar_c)

                # 3. Chandelier Trailing Stop (2.0x ATR) khi đạt >= +3.0R
                if self.enable_chandelier and r_dist > 0:
                    r_gain = (bar_c - pos["entry_price"]) / r_dist if pos["side"] == "BUY" else (pos["entry_price"] - bar_c) / r_dist
                    if r_gain >= self.chandelier_r_threshold or pos.get("is_chandelier_active", False):
                        pos["is_chandelier_active"] = True
                        if atr_i > 0:
                            if pos["side"] == "BUY":
                                chan_sl = pos["highest_price"] - self.chandelier_atr_mult * atr_i
                                if self.enable_microstructure_guards:
                                    from src.risk.microstructure_guards import apply_sl_deadband
                                    pos["stop_loss_price"] = apply_sl_deadband(chan_sl, pos["stop_loss_price"], atr_i, True)
                                else:
                                    pos["stop_loss_price"] = max(pos["stop_loss_price"], chan_sl)
                                if pos.get("pyramid_leg"):
                                    pos["pyramid_leg"]["stop_loss_price"] = max(pos["pyramid_leg"]["stop_loss_price"], pos["stop_loss_price"])
                                if pos.get("pyramid_leg_2"):
                                    pos["pyramid_leg_2"]["stop_loss_price"] = max(pos["pyramid_leg_2"]["stop_loss_price"], pos["stop_loss_price"])
                            else:
                                chan_sl = pos["lowest_price"] + self.chandelier_atr_mult * atr_i
                                if self.enable_microstructure_guards:
                                    from src.risk.microstructure_guards import apply_sl_deadband
                                    pos["stop_loss_price"] = apply_sl_deadband(chan_sl, pos["stop_loss_price"], atr_i, False)
                                else:
                                    pos["stop_loss_price"] = min(pos["stop_loss_price"], chan_sl)
                                if pos.get("pyramid_leg"):
                                    pos["pyramid_leg"]["stop_loss_price"] = min(pos["pyramid_leg"]["stop_loss_price"], pos["stop_loss_price"])
                                if pos.get("pyramid_leg_2"):
                                    pos["pyramid_leg_2"]["stop_loss_price"] = min(pos["pyramid_leg_2"]["stop_loss_price"], pos["stop_loss_price"])

            # -------------------------------------------------------------
            # F. LƯU EQUITY CURVE (Mark-to-Market)
            # -------------------------------------------------------------
            unrealized_pnl = 0.0
            for symbol, pos in open_positions.items():
                curr_c = aligned_data[symbol]["close"].iloc[i]
                pos["current_price"] = curr_c
                if pos["side"] == "BUY":
                    unrealized_pnl += (curr_c - pos["entry_price"]) * pos["units"]
                else:
                    unrealized_pnl += (pos["entry_price"] - curr_c) * pos["units"]

                for leg_key in ("pyramid_leg", "pyramid_leg_2"):
                    if pos.get(leg_key) is not None:
                        pyr = pos[leg_key]
                        if pos["side"] == "BUY":
                            unrealized_pnl += (curr_c - pyr["entry_price"]) * pyr["units"]
                        else:
                            unrealized_pnl += (pyr["entry_price"] - curr_c) * pyr["units"]

            equity_curve.append({
                "timestamp": ts,
                "equity": equity + unrealized_pnl,
                "cash": equity,
                "open_count": len(open_positions)
            })

        # -----------------------------------------------------------------
        # G. TẤT TOÁN VỊ THẾ CÒN MỞ Ở NẾN CUỐI CÙNG (END_OF_DATA Mark-to-Market)
        # -----------------------------------------------------------------
        last_ts = timestamps[-1]
        for symbol, pos in list(open_positions.items()):
            last_close = aligned_data[symbol]["close"].iloc[-1]
            side = pos["side"]
            entry_price = pos["entry_price"]
            units = pos["units"]
            entry_fee = pos["entry_fee"]
            accumulated_funding = pos["accumulated_funding"]

            if side == "BUY":
                exit_price = last_close * (1 - self.slippage_rate)
                gross_pnl = (exit_price - entry_price) * units
            else:
                exit_price = last_close * (1 + self.slippage_rate)
                gross_pnl = (entry_price - exit_price) * units

            exit_fee = exit_price * units * self.fee_rate
            net_pnl = gross_pnl - (entry_fee + exit_fee) - accumulated_funding
            total_fees_paid += (entry_fee + exit_fee)
            equity += gross_pnl - exit_fee

            trades.append(PortfolioTradeRecord(
                entry_time=pos["entry_time"],
                exit_time=last_ts,
                symbol=symbol,
                side=side,
                entry_price=entry_price,
                exit_price=exit_price,
                units=units,
                gross_pnl=gross_pnl,
                fee_paid=entry_fee + exit_fee,
                funding_paid=accumulated_funding,
                net_pnl=net_pnl,
                net_pnl_pct=(net_pnl / (entry_price * units)) * 100.0,
                exit_reason="END_OF_DATA",
                is_pyramid=False
            ))

            # Tất toán các pyramid leg nếu có
            for leg_key in ("pyramid_leg", "pyramid_leg_2"):
                if pos.get(leg_key) is not None:
                    pyr = pos[leg_key]
                    p_units = pyr["units"]
                    p_exit_fee = exit_price * p_units * self.fee_rate
                    total_fees_paid += (pyr["entry_fee"] + p_exit_fee)
                    p_gross = (exit_price - pyr["entry_price"]) * p_units if side == "BUY" else (pyr["entry_price"] - exit_price) * p_units
                    p_net = p_gross - (pyr["entry_fee"] + p_exit_fee) - pyr["accumulated_funding"]
                    equity += p_gross - p_exit_fee
                    trades.append(PortfolioTradeRecord(
                        entry_time=pyr["entry_time"],
                        exit_time=last_ts,
                        symbol=symbol,
                        side=side,
                        entry_price=pyr["entry_price"],
                        exit_price=exit_price,
                        units=p_units,
                        gross_pnl=p_gross,
                        fee_paid=pyr["entry_fee"] + p_exit_fee,
                        funding_paid=pyr["accumulated_funding"],
                        net_pnl=p_net,
                        net_pnl_pct=(p_net / (pyr["entry_price"] * p_units)) * 100.0,
                        exit_reason="END_OF_DATA",
                        is_pyramid=True
                    ))

            del open_positions[symbol]

        equity_curve.append({
            "timestamp": last_ts,
            "equity": equity,
            "cash": equity,
            "open_count": 0
        })

        equity_df = pd.DataFrame(equity_curve).set_index("timestamp")

        # Đối soát bảo toàn kế toán tuyệt đối (Zero-Leak Reconciliation)
        total_trade_pnl = sum(t.net_pnl for t in trades)
        equity_diff = equity - self.initial_capital
        discrepancy = abs(equity_diff - total_trade_pnl)
        if discrepancy > 1e-4:
            raise AssertionError(
                f"LỖI KẾ TOÁN ENGINE CRYPTO: Equity Diff (${equity_diff:.6f}) != Sum(Trade PnL) (${total_trade_pnl:.6f}). "
                f"Lệch: ${discrepancy:.6f}"
            )

        # 3. Tính toán các chỉ số định lượng toàn danh mục và từng tài sản
        metrics = self._calculate_metrics(equity_df, trades, total_fees_paid, total_funding_paid)
        return metrics, equity_df, trades

    def _calculate_metrics(
        self,
        equity_df: pd.DataFrame,
        trades: List[PortfolioTradeRecord],
        total_fees_paid: float,
        total_funding_paid: float
    ) -> PortfolioMetrics:
        final_equity = equity_df["equity"].iloc[-1]
        net_profit = final_equity - self.initial_capital
        total_return_pct = (net_profit / self.initial_capital) * 100.0

        start_date = equity_df.index[0]
        end_date = equity_df.index[-1]
        duration_days = (end_date - start_date).total_seconds() / 86400.0
        duration_years = max(duration_days / 365.25, 0.01)

        cagr_pct = (((final_equity / self.initial_capital) ** (1.0 / duration_years)) - 1.0) * 100.0

        # Sharpe & Sortino chuẩn hóa theo tần suất nến thực tế (1H ~ 8760, 4H ~ 2190)
        returns = equity_df["equity"].pct_change().dropna()
        if len(equity_df) > 1:
            time_deltas = (equity_df.index[1:] - equity_df.index[:-1]).total_seconds()
            median_step_hours = max(float(np.median(time_deltas)) / 3600.0, 1.0)
            periods_per_year = 8760.0 / median_step_hours
        else:
            periods_per_year = 8760.0
        annual_factor = np.sqrt(periods_per_year)

        mean_ret = returns.mean()
        std_ret = returns.std()
        sharpe_ratio = (mean_ret / (std_ret + 1e-9)) * annual_factor if std_ret > 0 else 0.0

        downside_ret = returns[returns < 0]
        downside_std = downside_ret.std()
        sortino_ratio = (mean_ret / (downside_std + 1e-9)) * annual_factor if downside_std > 0 else 0.0

        # Max Drawdown
        cummax = equity_df["equity"].cummax()
        drawdown = (equity_df["equity"] - cummax) / cummax
        max_drawdown_pct = abs(drawdown.min()) * 100.0

        calmar_ratio = cagr_pct / max_drawdown_pct if max_drawdown_pct > 0 else 0.0

        total_trades = len(trades)
        winning_trades = len([t for t in trades if t.net_pnl > 0])
        losing_trades = len([t for t in trades if t.net_pnl < 0])
        win_rate_pct = (winning_trades / total_trades * 100.0) if total_trades > 0 else 0.0

        gross_wins = sum(t.net_pnl for t in trades if t.net_pnl > 0)
        gross_losses = abs(sum(t.net_pnl for t in trades if t.net_pnl < 0))
        profit_factor = (gross_wins / gross_losses) if gross_losses > 0 else (99.0 if gross_wins > 0 else 0.0)

        avg_trade_pnl = (sum(t.net_pnl for t in trades) / total_trades) if total_trades > 0 else 0.0

        avg_win = (gross_wins / winning_trades) if winning_trades > 0 else 0.0
        avg_loss = (gross_losses / losing_trades) if losing_trades > 0 else 0.0
        payoff_ratio = (avg_win / avg_loss) if avg_loss > 0 else 0.0

        pyramid_trades_count = len([t for t in trades if t.is_pyramid])

        # Per-Asset Breakdown
        asset_breakdown: Dict[str, AssetPerformance] = {}
        symbols = set(t.symbol for t in trades)
        for sym in sorted(symbols):
            sym_trades = [t for t in trades if t.symbol == sym]
            n_t = len(sym_trades)
            w_t = len([t for t in sym_trades if t.net_pnl > 0])
            l_t = len([t for t in sym_trades if t.net_pnl < 0])
            wr = (w_t / n_t * 100.0) if n_t > 0 else 0.0
            net = sum(t.net_pnl for t in sym_trades)
            gw = sum(t.net_pnl for t in sym_trades if t.net_pnl > 0)
            gl = abs(sum(t.net_pnl for t in sym_trades if t.net_pnl < 0))
            pf = (gw / gl) if gl > 0 else (99.0 if gw > 0 else 0.0)
            fees = sum(t.fee_paid for t in sym_trades)
            fund = sum(t.funding_paid for t in sym_trades)

            asset_breakdown[sym] = AssetPerformance(
                symbol=sym,
                total_trades=n_t,
                winning_trades=w_t,
                losing_trades=l_t,
                win_rate_pct=wr,
                net_pnl=net,
                profit_factor=pf,
                fees_paid=fees,
                funding_paid=fund
            )

        return PortfolioMetrics(
            initial_capital=self.initial_capital,
            final_equity=final_equity,
            net_profit=net_profit,
            total_return_pct=total_return_pct,
            cagr_pct=cagr_pct,
            sharpe_ratio=sharpe_ratio,
            sortino_ratio=sortino_ratio,
            max_drawdown_pct=max_drawdown_pct,
            calmar_ratio=calmar_ratio,
            total_trades=total_trades,
            winning_trades=winning_trades,
            losing_trades=losing_trades,
            win_rate_pct=win_rate_pct,
            profit_factor=profit_factor,
            avg_trade_pnl=avg_trade_pnl,
            payoff_ratio=payoff_ratio,
            total_fees_paid=total_fees_paid,
            total_funding_paid=total_funding_paid,
            asset_breakdown=asset_breakdown,
            pyramid_trades_count=pyramid_trades_count
        )
