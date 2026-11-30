from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import List, Optional, Dict, Any, Tuple
import pandas as pd
import numpy as np
from src.core.logging import logger

@dataclass
class MT5TradeRecord:
    entry_time: datetime
    exit_time: datetime
    symbol: str
    side: str
    entry_price: float
    exit_price: float
    lots: float
    gross_pnl: float
    spread_cost: float
    slippage_cost: float
    swap_cost: float
    net_pnl: float
    net_pnl_pct: float
    exit_reason: str
    is_pyramid: bool = False

@dataclass
class MT5AssetPerformance:
    symbol: str
    total_trades: int
    winning_trades: int
    losing_trades: int
    win_rate_pct: float
    net_pnl: float
    profit_factor: float
    spread_cost: float
    slippage_cost: float
    swap_cost: float
    pyramid_trades: int

@dataclass
class MT5PortfolioMetrics:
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
    total_spread_cost: float
    total_slippage_cost: float
    total_swap_cost: float
    pyramid_trades_count: int
    asset_breakdown: Dict[str, MT5AssetPerformance] = field(default_factory=dict)

class MT5PortfolioEngine:
    """
    Multi-Asset Event-Driven Backtest Engine cho MetaTrader 5 (MT5 Shared Capital Pool):
    - Quản lý danh mục đa tài sản (Vàng XAUUSD, Chỉ số US100/USTEC, Forex USDJPY...) trên cùng tài khoản $5,000.
    - Quy tắc quản trị rủi ro danh mục:
      + Rủi ro cố định mỗi lệnh: 1.20% Equity.
      + Tối đa Max Open Positions = 2 (không tính lệnh nhồi Pyramid).
      + Không mở trùng vị thế cho cùng một symbol.
    - Hạch toán chuẩn xác theo Symbol Specs từ MT5:
      + `risk_per_lot_usd = (sl_dist / tick_size) * tick_value`.
      + `lots = floor(risk_amount / risk_per_lot / volume_step) * volume_step`.
      + `pnl_usd = ((exit - entry) / tick_size) * tick_value * lots` (cho Buy).
    - Ma sát thị trường thực tế:
      + Spread động từ nến MT5 (nhân 2x giờ Rollover 21:55 - 22:15 UTC).
      + Slippage 15 points mỗi chiều cho lệnh thị trường / Stop Loss.
      + Phí qua đêm (Overnight Swap) tại 22:00 UTC, Triple Swap vào thứ Tư.
    - Áp dụng đầy đủ Alpha v3.6:
      + Step A: Breakeven (+ spread + slippage) khi >= +1.5R.
      + Step B: Nhồi lệnh Pyramid 50% volume khi đóng nến vượt đỉnh/đáy mới (SL 2.5x ATR).
      + Chandelier Trailing Stop (2.0x ATR) từ mốc >= +3.0R (ratchet 1 chiều).
    - Bảo toàn kế toán tuyệt đối: Final Equity == Initial Capital + Sum(Trade Net PnL).
    """

    def __init__(
        self,
        symbol_specs: Dict[str, Dict[str, Any]],
        initial_capital: float = 5000.0,
        risk_per_trade: float = 0.012,        # 1.20% Equity
        max_open_positions: int = 2,           # Tối đa 2 vị thế mở đồng thời
        slippage_points: float = 15.0,         # 15 points trượt giá mỗi chiều
        rollover_hour_utc: int = 22,
        enable_pyramiding: bool = True,
        enable_chandelier: bool = True,
        pyramid_r_threshold: float = 1.5,
        pyramid_size_mult: float = 0.5,
        pyramid_atr_sl_mult: float = 2.5,
        chandelier_r_threshold: float = 3.0,
        chandelier_atr_mult: float = 2.0,
        fee_mult: float = 1.0,                 # Multiplier phục vụ Stress Test
    ):
        self.symbol_specs = symbol_specs
        self.initial_capital = initial_capital
        self.risk_per_trade = risk_per_trade
        self.max_open_positions = max_open_positions
        self.slippage_points = slippage_points
        self.rollover_hour_utc = rollover_hour_utc
        self.enable_pyramiding = enable_pyramiding
        self.enable_chandelier = enable_chandelier
        self.pyramid_r_threshold = pyramid_r_threshold
        self.pyramid_size_mult = pyramid_size_mult
        self.pyramid_atr_sl_mult = pyramid_atr_sl_mult
        self.chandelier_r_threshold = chandelier_r_threshold
        self.chandelier_atr_mult = chandelier_atr_mult
        self.fee_mult = fee_mult

    def calculate_lot_size(
        self,
        symbol: str,
        equity: float,
        entry_price: float,
        stop_loss_price: float
    ) -> float:
        spec = self.symbol_specs.get(symbol, {})
        tick_size = spec.get("tick_size", 0.01)
        tick_value = spec.get("tick_value", 1.0)
        volume_min = spec.get("volume_min", 0.01)
        volume_step = spec.get("volume_step", 0.01)
        volume_max = spec.get("volume_max", 100.0)

        sl_dist = abs(entry_price - stop_loss_price)
        if sl_dist <= 0 or equity <= 0:
            return volume_min

        risk_amount = equity * self.risk_per_trade
        risk_per_lot_usd = (sl_dist / tick_size) * tick_value
        if risk_per_lot_usd <= 0:
            return volume_min

        raw_lots = risk_amount / risk_per_lot_usd
        lots = np.floor(raw_lots / volume_step) * volume_step
        lots = round(lots, 2 if volume_step < 0.1 else 1)
        return float(np.clip(lots, volume_min, volume_max))

    def get_effective_spread_dist(self, symbol: str, row: pd.Series, ts: datetime) -> float:
        spec = self.symbol_specs.get(symbol, {})
        point = spec.get("point", 0.01)
        raw_spread_pts = row.get("spread_points", 25.0)
        spread_pts = max(float(raw_spread_pts), 10.0) * self.fee_mult
        if ts.hour in (21, 22):
            spread_pts *= 2.0
        return spread_pts * point

    def run(
        self,
        data_dict: Dict[str, pd.DataFrame],
        signals_dict: Dict[str, pd.DataFrame],
    ) -> Tuple[MT5PortfolioMetrics, pd.DataFrame, List[MT5TradeRecord]]:
        # Đồng bộ hóa trục thời gian chung
        common_index = None
        for sym, df in data_dict.items():
            if common_index is None:
                common_index = df.index
            else:
                common_index = common_index.intersection(df.index)

        common_index = common_index.sort_values()
        logger.info(f"MT5 Portfolio: Đã đồng bộ {len(data_dict)} tài sản trên {len(common_index)} nến chung.")

        aligned_data = {sym: data_dict[sym].reindex(common_index) for sym in data_dict}
        aligned_signals = {sym: signals_dict[sym].reindex(common_index) for sym in signals_dict}

        equity = self.initial_capital
        trades: List[MT5TradeRecord] = []
        equity_records = []
        open_positions: Dict[str, Dict[str, Any]] = {}

        timestamps = common_index

        for i in range(len(timestamps)):
            ts = timestamps[i]

            # -------------------------------------------------------------
            # 1. TÍNH PHÍ QUA ĐÊM (OVERNIGHT SWAP) TẠI 22:00 UTC
            # -------------------------------------------------------------
            if i > 0 and len(open_positions) > 0:
                prev_ts = timestamps[i - 1]
                rollover_dt = datetime(
                    prev_ts.year, prev_ts.month, prev_ts.day,
                    self.rollover_hour_utc, 0, 0,
                    tzinfo=timezone.utc
                )
                if prev_ts < rollover_dt <= ts:
                    is_triple = (rollover_dt.weekday() == 2)
                    mult = 3.0 if is_triple else 1.0

                    for symbol, pos in list(open_positions.items()):
                        spec = self.symbol_specs.get(symbol, {})
                        swap_rate = (spec.get("swap_long", -10.0) if pos["side"] == "BUY" else spec.get("swap_short", 2.0)) * self.fee_mult
                        # Swap cost tính bằng USD: âm là phí phải trừ
                        swap_orig = -1.0 * (swap_rate * pos["lots"] * mult)
                        pos["accumulated_swap_cost"] += swap_orig
                        equity -= swap_orig

                        if pos.get("pyramid_leg") is not None:
                            pyr = pos["pyramid_leg"]
                            swap_pyr = -1.0 * (swap_rate * pyr["lots"] * mult)
                            pyr["accumulated_swap_cost"] += swap_pyr
                            equity -= swap_pyr

            # -------------------------------------------------------------
            # 2. KIỂM TRA STOP LOSS / TAKE PROFIT TRONG NẾN
            # -------------------------------------------------------------
            for symbol in list(open_positions.keys()):
                pos = open_positions[symbol]
                df_sym = aligned_data[symbol]
                row = df_sym.iloc[i]
                bar_open = float(row["open"])
                bar_high = float(row["high"])
                bar_low = float(row["low"])
                bar_close = float(row["close"])

                spec = self.symbol_specs.get(symbol, {})
                tick_size = spec.get("tick_size", 0.01)
                tick_value = spec.get("tick_value", 1.0)
                point = spec.get("point", 0.01)
                spread_dist = self.get_effective_spread_dist(symbol, row, ts)
                slippage_dist = (self.slippage_points * point) * self.fee_mult

                pos_side = pos["side"]
                pos_sl = pos["stop_loss"]
                pos_tp = pos["take_profit"]

                exit_triggered = False
                exit_price = 0.0
                exit_reason = ""

                if pos_side == "BUY":
                    if bar_low <= pos_sl:
                        exit_triggered = True
                        exit_price = pos_sl
                        exit_reason = "STOP_LOSS"
                    elif pos_tp > 0 and bar_high >= pos_tp:
                        exit_triggered = True
                        exit_price = pos_tp
                        exit_reason = "TAKE_PROFIT"
                else:  # SELL
                    if bar_high >= pos_sl:
                        exit_triggered = True
                        exit_price = pos_sl
                        exit_reason = "STOP_LOSS"
                    elif pos_tp > 0 and bar_low <= pos_tp:
                        exit_triggered = True
                        exit_price = pos_tp
                        exit_reason = "TAKE_PROFIT"

                # Thoát pyramid leg riêng lẻ nếu chỉ chạm SL của pyramid
                pyr = pos.get("pyramid_leg")
                if pyr is not None and not exit_triggered:
                    pyr_sl = pyr["stop_loss"]
                    pyr_exit = False
                    pyr_exit_price = 0.0
                    if pos_side == "BUY" and bar_low <= pyr_sl:
                        pyr_exit = True
                        pyr_exit_price = pyr_sl
                    elif pos_side == "SELL" and bar_high >= pyr_sl:
                        pyr_exit = True
                        pyr_exit_price = pyr_sl

                    if pyr_exit:
                        exec_pyr_exit = pyr_exit_price - slippage_dist if pos_side == "BUY" else pyr_exit_price + spread_dist + slippage_dist
                        pyr_gross = (
                            ((exec_pyr_exit - pyr["exec_entry_price"]) / tick_size) * tick_value * pyr["lots"]
                            if pos_side == "BUY"
                            else ((pyr["exec_entry_price"] - exec_pyr_exit) / tick_size) * tick_value * pyr["lots"]
                        )
                        pyr_net = pyr_gross - pyr["accumulated_swap_cost"]
                        equity += pyr_gross

                        trades.append(MT5TradeRecord(
                            entry_time=pyr["entry_time"],
                            exit_time=ts,
                            symbol=symbol,
                            side=pos_side,
                            entry_price=pyr["exec_entry_price"],
                            exit_price=exec_pyr_exit,
                            lots=pyr["lots"],
                            gross_pnl=pyr_gross + pyr["entry_spread_cost"] + pyr["entry_slippage_cost"],
                            spread_cost=pyr["entry_spread_cost"] + (spread_dist / tick_size * tick_value * pyr["lots"] if pos_side == "SELL" else 0.0),
                            slippage_cost=pyr["entry_slippage_cost"] + (slippage_dist / tick_size * tick_value * pyr["lots"]),
                            swap_cost=pyr["accumulated_swap_cost"],
                            net_pnl=pyr_net,
                            net_pnl_pct=(pyr_net / equity) * 100.0,
                            exit_reason="PYRAMID_STOP_LOSS",
                            is_pyramid=True
                        ))
                        pos["pyramid_leg"] = None

                # Nếu vị thế gốc thoát -> Đóng cả vị thế gốc và pyramid leg (nếu còn)
                if exit_triggered:
                    exec_exit_price = exit_price - slippage_dist if pos_side == "BUY" else exit_price + spread_dist + slippage_dist
                    gross_pnl = (
                        ((exec_exit_price - pos["exec_entry_price"]) / tick_size) * tick_value * pos["lots"]
                        if pos_side == "BUY"
                        else ((pos["exec_entry_price"] - exec_exit_price) / tick_size) * tick_value * pos["lots"]
                    )
                    net_pnl = gross_pnl - pos["accumulated_swap_cost"]
                    equity += gross_pnl

                    trades.append(MT5TradeRecord(
                        entry_time=pos["entry_time"],
                        exit_time=ts,
                        symbol=symbol,
                        side=pos_side,
                        entry_price=pos["exec_entry_price"],
                        exit_price=exec_exit_price,
                        lots=pos["lots"],
                        gross_pnl=gross_pnl + pos["entry_spread_cost"] + pos["entry_slippage_cost"],
                        spread_cost=pos["entry_spread_cost"] + (spread_dist / tick_size * tick_value * pos["lots"] if pos_side == "SELL" else 0.0),
                        slippage_cost=pos["entry_slippage_cost"] + (slippage_dist / tick_size * tick_value * pos["lots"]),
                        swap_cost=pos["accumulated_swap_cost"],
                        net_pnl=net_pnl,
                        net_pnl_pct=(net_pnl / equity) * 100.0,
                        exit_reason=exit_reason,
                        is_pyramid=False
                    ))

                    if pos.get("pyramid_leg") is not None:
                        pyr = pos["pyramid_leg"]
                        pyr_gross = (
                            ((exec_exit_price - pyr["exec_entry_price"]) / tick_size) * tick_value * pyr["lots"]
                            if pos_side == "BUY"
                            else ((pyr["exec_entry_price"] - exec_exit_price) / tick_size) * tick_value * pyr["lots"]
                        )
                        pyr_net = pyr_gross - pyr["accumulated_swap_cost"]
                        equity += pyr_gross
                        trades.append(MT5TradeRecord(
                            entry_time=pyr["entry_time"],
                            exit_time=ts,
                            symbol=symbol,
                            side=pos_side,
                            entry_price=pyr["exec_entry_price"],
                            exit_price=exec_exit_price,
                            lots=pyr["lots"],
                            gross_pnl=pyr_gross + pyr["entry_spread_cost"] + pyr["entry_slippage_cost"],
                            spread_cost=pyr["entry_spread_cost"] + (spread_dist / tick_size * tick_value * pyr["lots"] if pos_side == "SELL" else 0.0),
                            slippage_cost=pyr["entry_slippage_cost"] + (slippage_dist / tick_size * tick_value * pyr["lots"]),
                            swap_cost=pyr["accumulated_swap_cost"],
                            net_pnl=pyr_net,
                            net_pnl_pct=(pyr_net / equity) * 100.0,
                            exit_reason=exit_reason,
                            is_pyramid=True
                        ))

                    del open_positions[symbol]

            # -------------------------------------------------------------
            # 3. KIỂM TRA TÍN HIỆU TỪ NẾN TRƯỚC ĐÓ (t-1)
            # -------------------------------------------------------------
            if i > 0:
                prev_ts = timestamps[i - 1]
                for symbol in aligned_data:
                    sig_df = aligned_signals[symbol]
                    if prev_ts not in sig_df.index:
                        continue

                    prev_signal = sig_df.loc[prev_ts]
                    sig = prev_signal.get("signal", "HOLD")
                    exit_long = bool(prev_signal.get("exit_long", False))
                    exit_short = bool(prev_signal.get("exit_short", False))
                    atr_val = float(prev_signal.get("atr", 0.0))

                    df_sym = aligned_data[symbol]
                    row = df_sym.iloc[i]
                    bar_open = float(row["open"])

                    spec = self.symbol_specs.get(symbol, {})
                    tick_size = spec.get("tick_size", 0.01)
                    tick_value = spec.get("tick_value", 1.0)
                    point = spec.get("point", 0.01)
                    spread_dist = self.get_effective_spread_dist(symbol, row, ts)
                    slippage_dist = (self.slippage_points * point) * self.fee_mult

                    # 3.1. THOÁT LỆNH THEO SIGNAL EXIT
                    if symbol in open_positions:
                        pos = open_positions[symbol]
                        should_exit = False
                        if pos["side"] == "BUY" and exit_long:
                            should_exit = True
                        elif pos["side"] == "SELL" and exit_short:
                            should_exit = True

                        if should_exit:
                            exec_exit_price = bar_open - slippage_dist if pos["side"] == "BUY" else bar_open + spread_dist + slippage_dist
                            gross_pnl = (
                                ((exec_exit_price - pos["exec_entry_price"]) / tick_size) * tick_value * pos["lots"]
                                if pos["side"] == "BUY"
                                else ((pos["exec_entry_price"] - exec_exit_price) / tick_size) * tick_value * pos["lots"]
                            )
                            net_pnl = gross_pnl - pos["accumulated_swap_cost"]
                            equity += gross_pnl

                            trades.append(MT5TradeRecord(
                                entry_time=pos["entry_time"],
                                exit_time=ts,
                                symbol=symbol,
                                side=pos["side"],
                                entry_price=pos["exec_entry_price"],
                                exit_price=exec_exit_price,
                                lots=pos["lots"],
                                gross_pnl=gross_pnl + pos["entry_spread_cost"] + pos["entry_slippage_cost"],
                                spread_cost=pos["entry_spread_cost"] + (spread_dist / tick_size * tick_value * pos["lots"] if pos["side"] == "SELL" else 0.0),
                                slippage_cost=pos["entry_slippage_cost"] + (slippage_dist / tick_size * tick_value * pos["lots"]),
                                swap_cost=pos["accumulated_swap_cost"],
                                net_pnl=net_pnl,
                                net_pnl_pct=(net_pnl / equity) * 100.0,
                                exit_reason="SIGNAL_EXIT",
                                is_pyramid=False
                            ))

                            if pos.get("pyramid_leg") is not None:
                                pyr = pos["pyramid_leg"]
                                pyr_gross = (
                                    ((exec_exit_price - pyr["exec_entry_price"]) / tick_size) * tick_value * pyr["lots"]
                                    if pos["side"] == "BUY"
                                    else ((pyr["exec_entry_price"] - exec_exit_price) / tick_size) * tick_value * pyr["lots"]
                                )
                                pyr_net = pyr_gross - pyr["accumulated_swap_cost"]
                                equity += pyr_gross
                                trades.append(MT5TradeRecord(
                                    entry_time=pyr["entry_time"],
                                    exit_time=ts,
                                    symbol=symbol,
                                    side=pos["side"],
                                    entry_price=pyr["exec_entry_price"],
                                    exit_price=exec_exit_price,
                                    lots=pyr["lots"],
                                    gross_pnl=pyr_gross + pyr["entry_spread_cost"] + pyr["entry_slippage_cost"],
                                    spread_cost=pyr["entry_spread_cost"] + (spread_dist / tick_size * tick_value * pyr["lots"] if pos["side"] == "SELL" else 0.0),
                                    slippage_cost=pyr["entry_slippage_cost"] + (slippage_dist / tick_size * tick_value * pyr["lots"]),
                                    swap_cost=pyr["accumulated_swap_cost"],
                                    net_pnl=pyr_net,
                                    net_pnl_pct=(pyr_net / equity) * 100.0,
                                    exit_reason="SIGNAL_EXIT",
                                    is_pyramid=True
                                ))

                            del open_positions[symbol]

                    # 3.2. KHỚP LỆNH PYRAMID PENDING
                    if symbol in open_positions:
                        pos = open_positions[symbol]
                        if pos.get("pending_pyramid") and pos.get("pyramid_leg") is None:
                            volume_step = spec.get("volume_step", 0.01)
                            volume_min = spec.get("volume_min", 0.01)
                            pyr_lots = max(round((pos["lots"] * self.pyramid_size_mult) / volume_step) * volume_step, volume_min)
                            pyr_lots = round(pyr_lots, 2 if volume_step < 0.1 else 1)

                            if pos["side"] == "BUY":
                                pyr_exec = bar_open + spread_dist + slippage_dist
                                pyr_sl = pyr_exec - self.pyramid_atr_sl_mult * atr_val
                                pyr_spread = (spread_dist / tick_size) * tick_value * pyr_lots
                                pyr_slip = (slippage_dist / tick_size) * tick_value * pyr_lots
                            else:
                                pyr_exec = bar_open - slippage_dist
                                pyr_sl = pyr_exec + self.pyramid_atr_sl_mult * atr_val
                                pyr_spread = 0.0
                                pyr_slip = (slippage_dist / tick_size) * tick_value * pyr_lots

                            pos["pyramid_leg"] = {
                                "entry_time": ts,
                                "exec_entry_price": pyr_exec,
                                "lots": pyr_lots,
                                "stop_loss": pyr_sl,
                                "entry_spread_cost": pyr_spread,
                                "entry_slippage_cost": pyr_slip,
                                "accumulated_swap_cost": 0.0,
                            }
                            pos["pyramid_count"] = 1
                            pos["pending_pyramid"] = False

                    # 3.3. VÀO LỆNH GỐC MỚI (ENTRY SIGNAL)
                    if symbol not in open_positions and sig in ("BUY", "SELL"):
                        # Kiểm tra Max Open Positions (không tính pyramid)
                        if len(open_positions) < self.max_open_positions and atr_val > 0:
                            if sig == "BUY":
                                exec_entry_price = bar_open + spread_dist + slippage_dist
                                sl_dist = atr_val * 3.0
                                stop_loss = exec_entry_price - sl_dist
                                entry_spread_cost = (spread_dist / tick_size) * tick_value
                            else:
                                exec_entry_price = bar_open - slippage_dist
                                sl_dist = atr_val * 3.0
                                stop_loss = exec_entry_price + sl_dist
                                entry_spread_cost = 0.0

                            lots = self.calculate_lot_size(symbol, equity, exec_entry_price, stop_loss)
                            entry_spread_cost *= lots
                            entry_slippage_cost = (slippage_dist / tick_size) * tick_value * lots

                            open_positions[symbol] = {
                                "symbol": symbol,
                                "side": sig,
                                "entry_time": ts,
                                "exec_entry_price": exec_entry_price,
                                "lots": lots,
                                "stop_loss": stop_loss,
                                "take_profit": 0.0,
                                "entry_spread_cost": entry_spread_cost,
                                "entry_slippage_cost": entry_slippage_cost,
                                "accumulated_swap_cost": 0.0,
                                "initial_risk_dist": sl_dist,
                                "highest_price": bar_open,
                                "lowest_price": bar_open,
                                "prev_highest_close": bar_open,
                                "prev_lowest_close": bar_open,
                                "is_breakeven_moved": False,
                                "is_chandelier_active": False,
                                "pyramid_leg": None,
                                "pyramid_count": 0,
                                "pending_pyramid": False,
                            }

            # -------------------------------------------------------------
            # 4. CẬP NHẬT ALPHA V3.6: BREAKEVEN, PYRAMIDING & CHANDELIER
            # -------------------------------------------------------------
            for symbol, pos in open_positions.items():
                df_sym = aligned_data[symbol]
                row = df_sym.iloc[i]
                bar_high = float(row["high"])
                bar_low = float(row["low"])
                bar_close = float(row["close"])
                atr_now = float(row.get("atr", 0.0))

                spec = self.symbol_specs.get(symbol, {})
                point = spec.get("point", 0.01)
                spread_dist = self.get_effective_spread_dist(symbol, row, ts)
                slippage_dist = (self.slippage_points * point) * self.fee_mult

                pos["highest_price"] = max(pos.get("highest_price", pos["exec_entry_price"]), bar_high)
                pos["lowest_price"] = min(pos.get("lowest_price", pos["exec_entry_price"]), bar_low)

                r_dist = pos["initial_risk_dist"]

                # Step A: Breakeven (+ spread + slippage) khi >= +1.5R
                if self.enable_pyramiding and not pos["is_breakeven_moved"] and r_dist > 0:
                    r_gain = (
                        (bar_close - pos["exec_entry_price"]) / r_dist
                        if pos["side"] == "BUY"
                        else (pos["exec_entry_price"] - bar_close) / r_dist
                    )
                    if r_gain >= self.pyramid_r_threshold:
                        pos["is_breakeven_moved"] = True
                        if pos["side"] == "BUY":
                            be_sl = pos["exec_entry_price"] + spread_dist + 2.0 * slippage_dist
                            pos["stop_loss"] = max(pos["stop_loss"], be_sl)
                        else:
                            be_sl = pos["exec_entry_price"] - (spread_dist + 2.0 * slippage_dist)
                            pos["stop_loss"] = min(pos["stop_loss"], be_sl)

                # Step B: Trigger nhồi lệnh khi nến đóng phá đỉnh/đáy mới
                if (
                    self.enable_pyramiding
                    and pos["is_breakeven_moved"]
                    and pos.get("pyramid_count", 0) == 0
                    and pos.get("pyramid_leg") is None
                    and not pos.get("pending_pyramid", False)
                ):
                    if pos["side"] == "BUY":
                        if bar_close > pos.get("prev_highest_close", pos["exec_entry_price"]):
                            pos["pending_pyramid"] = True
                    else:
                        if bar_close < pos.get("prev_lowest_close", pos["exec_entry_price"]):
                            pos["pending_pyramid"] = True

                pos["prev_highest_close"] = max(pos.get("prev_highest_close", pos["exec_entry_price"]), bar_close)
                pos["prev_lowest_close"] = min(pos.get("prev_lowest_close", pos["exec_entry_price"]), bar_close)

                # Chandelier Trailing Stop (2.0x ATR) từ >= +3.0R
                if self.enable_chandelier and r_dist > 0:
                    r_gain = (
                        (bar_close - pos["exec_entry_price"]) / r_dist
                        if pos["side"] == "BUY"
                        else (pos["exec_entry_price"] - bar_close) / r_dist
                    )
                    if r_gain >= self.chandelier_r_threshold or pos.get("is_chandelier_active", False):
                        pos["is_chandelier_active"] = True
                        if atr_now > 0:
                            if pos["side"] == "BUY":
                                chan_sl = pos["highest_price"] - self.chandelier_atr_mult * atr_now
                                pos["stop_loss"] = max(pos["stop_loss"], chan_sl)
                                if pos.get("pyramid_leg"):
                                    pos["pyramid_leg"]["stop_loss"] = max(pos["pyramid_leg"]["stop_loss"], chan_sl)
                            else:
                                chan_sl = pos["lowest_price"] + self.chandelier_atr_mult * atr_now
                                pos["stop_loss"] = min(pos["stop_loss"], chan_sl)
                                if pos.get("pyramid_leg"):
                                    pos["pyramid_leg"]["stop_loss"] = min(pos["pyramid_leg"]["stop_loss"], chan_sl)

            # -------------------------------------------------------------
            # 5. GHI NHẬN EQUITY CUỐI NẾN (MARK-TO-MARKET)
            # -------------------------------------------------------------
            unrealized_pnl = 0.0
            for symbol, pos in open_positions.items():
                df_sym = aligned_data[symbol]
                bar_close = float(df_sym["close"].iloc[i])
                spec = self.symbol_specs.get(symbol, {})
                tick_size = spec.get("tick_size", 0.01)
                tick_value = spec.get("tick_value", 1.0)

                if pos["side"] == "BUY":
                    pnl = ((bar_close - pos["exec_entry_price"]) / tick_size) * tick_value * pos["lots"]
                else:
                    pnl = ((pos["exec_entry_price"] - bar_close) / tick_size) * tick_value * pos["lots"]
                unrealized_pnl += pnl

                if pos.get("pyramid_leg") is not None:
                    pyr = pos["pyramid_leg"]
                    if pos["side"] == "BUY":
                        pnl_p = ((bar_close - pyr["exec_entry_price"]) / tick_size) * tick_value * pyr["lots"]
                    else:
                        pnl_p = ((pyr["exec_entry_price"] - bar_close) / tick_size) * tick_value * pyr["lots"]
                    unrealized_pnl += pnl_p

            equity_records.append({
                "timestamp": ts,
                "equity": equity + unrealized_pnl,
                "cash": equity,
                "open_count": len(open_positions)
            })

        # -----------------------------------------------------------------
        # 6. TẤT TOÁN VỊ THẾ CUỐI KỲ (END OF DATA)
        # -----------------------------------------------------------------
        last_ts = timestamps[-1]
        for symbol, pos in list(open_positions.items()):
            df_sym = aligned_data[symbol]
            row = df_sym.iloc[-1]
            last_close = float(row["close"])
            spec = self.symbol_specs.get(symbol, {})
            tick_size = spec.get("tick_size", 0.01)
            tick_value = spec.get("tick_value", 1.0)
            point = spec.get("point", 0.01)
            spread_dist = self.get_effective_spread_dist(symbol, row, last_ts)
            slippage_dist = (self.slippage_points * point) * self.fee_mult

            pos_side = pos["side"]
            exec_exit_price = last_close - slippage_dist if pos_side == "BUY" else last_close + spread_dist + slippage_dist

            gross_pnl = (
                ((exec_exit_price - pos["exec_entry_price"]) / tick_size) * tick_value * pos["lots"]
                if pos_side == "BUY"
                else ((pos["exec_entry_price"] - exec_exit_price) / tick_size) * tick_value * pos["lots"]
            )
            net_pnl = gross_pnl - pos["accumulated_swap_cost"]
            equity += gross_pnl

            trades.append(MT5TradeRecord(
                entry_time=pos["entry_time"],
                exit_time=last_ts,
                symbol=symbol,
                side=pos_side,
                entry_price=pos["exec_entry_price"],
                exit_price=exec_exit_price,
                lots=pos["lots"],
                gross_pnl=gross_pnl + pos["entry_spread_cost"] + pos["entry_slippage_cost"],
                spread_cost=pos["entry_spread_cost"] + (spread_dist / tick_size * tick_value * pos["lots"] if pos_side == "SELL" else 0.0),
                slippage_cost=pos["entry_slippage_cost"] + (slippage_dist / tick_size * tick_value * pos["lots"]),
                swap_cost=pos["accumulated_swap_cost"],
                net_pnl=net_pnl,
                net_pnl_pct=(net_pnl / equity) * 100.0,
                exit_reason="END_OF_DATA",
                is_pyramid=False
            ))

            if pos.get("pyramid_leg") is not None:
                pyr = pos["pyramid_leg"]
                pyr_gross = (
                    ((exec_exit_price - pyr["exec_entry_price"]) / tick_size) * tick_value * pyr["lots"]
                    if pos_side == "BUY"
                    else ((pyr["exec_entry_price"] - exec_exit_price) / tick_size) * tick_value * pyr["lots"]
                )
                pyr_net = pyr_gross - pyr["accumulated_swap_cost"]
                equity += pyr_gross
                trades.append(MT5TradeRecord(
                    entry_time=pyr["entry_time"],
                    exit_time=last_ts,
                    symbol=symbol,
                    side=pos_side,
                    entry_price=pyr["exec_entry_price"],
                    exit_price=exec_exit_price,
                    lots=pyr["lots"],
                    gross_pnl=pyr_gross + pyr["entry_spread_cost"] + pyr["entry_slippage_cost"],
                    spread_cost=pyr["entry_spread_cost"] + (spread_dist / tick_size * tick_value * pyr["lots"] if pos_side == "SELL" else 0.0),
                    slippage_cost=pyr["entry_slippage_cost"] + (slippage_dist / tick_size * tick_value * pyr["lots"]),
                    swap_cost=pyr["accumulated_swap_cost"],
                    net_pnl=pyr_net,
                    net_pnl_pct=(pyr_net / equity) * 100.0,
                    exit_reason="END_OF_DATA",
                    is_pyramid=True
                ))

            del open_positions[symbol]

        equity_records.append({
            "timestamp": last_ts,
            "equity": equity,
            "cash": equity,
            "open_count": 0
        })

        equity_df = pd.DataFrame(equity_records).set_index("timestamp")

        # Đối soát bảo toàn kế toán tuyệt đối
        total_trade_pnl = sum(t.net_pnl for t in trades)
        equity_diff = equity - self.initial_capital
        discrepancy = abs(equity_diff - total_trade_pnl)
        if discrepancy > 1e-4:
            raise AssertionError(
                f"LỖI KẾ TOÁN MT5 PORTFOLIO: Equity Diff (${equity_diff:.6f}) != Sum(Trade PnL) (${total_trade_pnl:.6f}). "
                f"Lệch: ${discrepancy:.6f}"
            )

        metrics = self._calculate_metrics(equity_df, trades)
        return metrics, equity_df, trades

    def _calculate_metrics(self, equity_df: pd.DataFrame, trades: List[MT5TradeRecord]) -> MT5PortfolioMetrics:
        final_equity = equity_df["equity"].iloc[-1]
        net_profit = final_equity - self.initial_capital
        total_return_pct = (net_profit / self.initial_capital) * 100.0

        start_date = equity_df.index[0]
        end_date = equity_df.index[-1]
        duration_days = (end_date - start_date).total_seconds() / 86400.0
        duration_years = max(duration_days / 365.25, 0.01)

        cagr_pct = (((final_equity / self.initial_capital) ** (1.0 / duration_years)) - 1.0) * 100.0

        daily_series = equity_df["equity"].resample("1D").last().dropna()
        daily_returns = daily_series.pct_change().dropna()

        mean_ret = daily_returns.mean()
        std_ret = daily_returns.std()
        annual_factor = np.sqrt(365.25)
        sharpe_ratio = (mean_ret / (std_ret + 1e-9)) * annual_factor if std_ret > 0 else 0.0

        downside_ret = daily_returns[daily_returns < 0]
        downside_std = downside_ret.std()
        sortino_ratio = (mean_ret / (downside_std + 1e-9)) * annual_factor if downside_std > 0 else 0.0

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

        total_spread = sum(t.spread_cost for t in trades)
        total_slippage = sum(t.slippage_cost for t in trades)
        total_swap = sum(t.swap_cost for t in trades)
        pyramid_trades_count = len([t for t in trades if t.is_pyramid])

        # Phân rã theo từng mã
        asset_breakdown: Dict[str, MT5AssetPerformance] = {}
        symbols = set(t.symbol for t in trades)
        for sym in sorted(symbols):
            st = [t for t in trades if t.symbol == sym]
            n_t = len(st)
            w_t = len([t for t in st if t.net_pnl > 0])
            l_t = len([t for t in st if t.net_pnl < 0])
            wr = (w_t / n_t * 100.0) if n_t > 0 else 0.0
            gw = sum(t.net_pnl for t in st if t.net_pnl > 0)
            gl = abs(sum(t.net_pnl for t in st if t.net_pnl < 0))
            pf = (gw / gl) if gl > 0 else (99.0 if gw > 0 else 0.0)
            sp = sum(t.spread_cost for t in st)
            sl = sum(t.slippage_cost for t in st)
            sw = sum(t.swap_cost for t in st)
            py = len([t for t in st if t.is_pyramid])
            asset_breakdown[sym] = MT5AssetPerformance(
                symbol=sym,
                total_trades=n_t,
                winning_trades=w_t,
                losing_trades=l_t,
                win_rate_pct=wr,
                net_pnl=sum(t.net_pnl for t in st),
                profit_factor=pf,
                spread_cost=sp,
                slippage_cost=sl,
                swap_cost=sw,
                pyramid_trades=py
            )

        return MT5PortfolioMetrics(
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
            total_spread_cost=total_spread,
            total_slippage_cost=total_slippage,
            total_swap_cost=total_swap,
            pyramid_trades_count=pyramid_trades_count,
            asset_breakdown=asset_breakdown
        )
