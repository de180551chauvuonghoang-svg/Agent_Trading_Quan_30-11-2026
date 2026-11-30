from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import List, Optional, Dict, Any, Tuple
import pandas as pd
import numpy as np
from src.core.logging import logger

@dataclass
class GoldTradeRecord:
    entry_time: datetime
    exit_time: datetime
    symbol: str
    side: str
    entry_price: float
    exit_price: float
    lots: float
    units: float  # lots * contract_size (oz)
    gross_pnl: float
    spread_cost: float
    slippage_cost: float
    swap_cost: float
    net_pnl: float
    net_pnl_pct: float
    exit_reason: str
    is_pyramid: bool = False
    pyramid_level: int = 0

@dataclass
class GoldBacktestMetrics:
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
    pyramid_trades_count: int = 0

class GoldBacktestEngine:
    """
    Event-Driven Backtest Engine chuyên biệt cho thị trường Vàng CFD (XAU/USD):
    - Đơn vị giao dịch chuẩn Forex/CFD: 1.0 Lot = 100 oz Vàng. Bước nhảy lot = 0.01 lot.
    - Ma sát thị trường thực tế:
      + Spread động từ dữ liệu MT5 (tối thiểu 25 points = $0.25/oz).
      + Slippage thực thi mặc định: $0.15/oz mỗi chiều.
      + Giãn spread giờ chuyển ngày (Rollover 21:55 - 22:15 UTC): Nhân đôi spread.
      + Phí qua đêm (Overnight Swap): Tính tại 22:00 UTC mỗi ngày.
        * Long Swap: -$15.0 / lot / đêm.
        * Short Swap: +$2.0 / lot / đêm.
        * Triple Swap: Nhân 3 lần vào thứ Tư (Wednesday rollover).
    - Quản lý vốn Fixed Fractional: Risk 0.75% - 1.20% Equity theo ATR Stop Loss.
    - Hỗ trợ Alpha v3.6 Upgrades (Breakeven + Risk-Free Pyramiding + Chandelier Trailing Stop).
    - Kế toán bảo toàn vốn tuyệt đối (Sai số $0.000000):
      Final Equity == Initial Capital + Sum(Trade Net PnL).
    - Tất toán vị thế cuối kỳ: END_OF_DATA đảm bảo không bỏ sót lệnh mở.
    """

    def __init__(
        self,
        initial_capital: float = 5000.0,
        contract_size: float = 100.0,         # 100 oz / 1 Lot
        min_spread_points: float = 25.0,      # Tối thiểu 25 points = $0.25/oz
        point_value: float = 0.01,            # 1 point = $0.01
        slippage_usd: float = 0.15,           # $0.15/oz slippage mỗi chiều
        long_swap_per_lot: float = -15.0,     # -$15.0 / lot / đêm
        short_swap_per_lot: float = 2.0,      # +$2.0 / lot / đêm
        rollover_hour_utc: int = 22,          # Điểm tính Swap lúc 22:00 UTC
        risk_per_trade: float = 0.0075,       # 0.75% Equity / lệnh
        min_lots: float = 0.01,
        max_lots: float = 5.0,
        enable_pyramiding: bool = False,
        enable_chandelier: bool = False,
        pyramid_r_threshold: float = 1.5,
        pyramid_size_mult: float = 0.5,
        pyramid_atr_sl_mult: float = 2.5,
        gold_max_pyramids: int = 1,
        pyramid2_r_threshold: float = 2.5,
        pyramid2_size_mult: float = 0.25,
        pyramid2_atr_sl_mult: float = 2.0,
        chandelier_r_threshold: float = 3.0,
        chandelier_atr_mult: float = 2.0,
        enable_vol_circuit_breaker: bool = False,
        enable_microstructure_guards: bool = False,
    ):
        self.initial_capital = initial_capital
        self.contract_size = contract_size
        self.min_spread_points = min_spread_points
        self.point_value = point_value
        self.slippage_usd = slippage_usd
        self.long_swap_per_lot = long_swap_per_lot
        self.short_swap_per_lot = short_swap_per_lot
        self.rollover_hour_utc = rollover_hour_utc
        self.risk_per_trade = risk_per_trade
        self.min_lots = min_lots
        self.max_lots = max_lots
        self.enable_pyramiding = enable_pyramiding
        self.enable_chandelier = enable_chandelier
        self.pyramid_r_threshold = pyramid_r_threshold
        self.pyramid_size_mult = pyramid_size_mult
        self.pyramid_atr_sl_mult = pyramid_atr_sl_mult
        self.gold_max_pyramids = gold_max_pyramids
        self.pyramid2_r_threshold = pyramid2_r_threshold
        self.pyramid2_size_mult = pyramid2_size_mult
        self.pyramid2_atr_sl_mult = pyramid2_atr_sl_mult
        self.chandelier_r_threshold = chandelier_r_threshold
        self.chandelier_atr_mult = chandelier_atr_mult
        self.enable_vol_circuit_breaker = enable_vol_circuit_breaker
        self.enable_microstructure_guards = enable_microstructure_guards

    def calculate_lot_size(
        self,
        equity: float,
        entry_price: float,
        stop_loss_price: float
    ) -> float:
        """Tính số Lot tối ưu dựa trên ATR Stop Loss và rủi ro tài khoản."""
        sl_distance = abs(entry_price - stop_loss_price)
        if sl_distance <= 0 or equity <= 0:
            return self.min_lots

        risk_amount = equity * self.risk_per_trade
        risk_per_lot = sl_distance * self.contract_size
        if risk_per_lot <= 0:
            return self.min_lots

        raw_lots = risk_amount / risk_per_lot
        lots = np.floor(raw_lots * 100.0) / 100.0
        return float(np.clip(lots, self.min_lots, self.max_lots))

    def get_effective_spread(self, row: pd.Series, ts: datetime) -> float:
        """Tính spread thực tế tại thời điểm khớp nến ($/oz)."""
        raw_spread_pts = row.get("spread_points", self.min_spread_points)
        spread_pts = max(float(raw_spread_pts), self.min_spread_points)
        spread_usd = spread_pts * self.point_value

        # Nhân đôi spread nếu rơi vào khung giờ Rollover (21:00 hoặc 22:00 UTC)
        if ts.hour in (21, 22):
            spread_usd *= 2.0

        return spread_usd

    def run(self, df: pd.DataFrame, signals_df: pd.DataFrame) -> Tuple[GoldBacktestMetrics, pd.DataFrame, List[GoldTradeRecord]]:
        """
        Khởi chạy Event-Driven Backtest:
        - Tín hiệu được sinh từ signals_df (kết quả nến t đóng).
        - Khớp lệnh thực thi tại Open nến t+1.
        """
        data = df.copy()
        if not isinstance(data.index, pd.DatetimeIndex):
            data["timestamp"] = pd.to_datetime(data["timestamp"], utc=True)
            data = data.set_index("timestamp")
        data = data.sort_index()

        trades: List[GoldTradeRecord] = []
        equity_records = []

        current_equity = self.initial_capital
        vol_shock_series = None
        if self.enable_vol_circuit_breaker:
            from src.risk.microstructure_guards import compute_volatility_shock_series
            vol_shock_series = compute_volatility_shock_series(data)

        # Trạng thái vị thế đang mở
        open_pos: Optional[Dict[str, Any]] = None

        timestamps = data.index

        for i in range(len(timestamps)):
            ts: datetime = timestamps[i]
            row = data.iloc[i]
            bar_open = float(row["open"])
            bar_high = float(row["high"])
            bar_low = float(row["low"])
            bar_close = float(row["close"])

            # 1. TÍNH PHÍ QUA ĐÊM (OVERNIGHT SWAP) TẠI 22:00 UTC
            if open_pos is not None and i > 0:
                prev_ts = timestamps[i - 1]
                rollover_dt = datetime(
                    prev_ts.year, prev_ts.month, prev_ts.day,
                    self.rollover_hour_utc, 0, 0,
                    tzinfo=timezone.utc
                )
                if prev_ts < rollover_dt <= ts:
                    is_triple = (rollover_dt.weekday() == 2)
                    mult = 3.0 if is_triple else 1.0

                    swap_rate = (
                        self.long_swap_per_lot if open_pos["side"] == "BUY"
                        else self.short_swap_per_lot
                    )
                    nightly_swap_orig = -1.0 * (swap_rate * open_pos["lots"] * mult)
                    open_pos["accumulated_swap_cost"] += nightly_swap_orig

                    for pyr in open_pos.get("pyramid_legs", []):
                        nightly_swap_pyr = -1.0 * (swap_rate * pyr["lots"] * mult)
                        pyr["accumulated_swap_cost"] += nightly_swap_pyr

            # 2. KIỂM TRA STOP LOSS / TAKE PROFIT NỘI BỘ TRONG NẾN
            if open_pos is not None:
                pos_side = open_pos["side"]
                pos_sl = open_pos["stop_loss"]
                pos_tp = open_pos["take_profit"]
                exit_triggered = False
                exit_price = 0.0
                exit_reason = ""

                # Kiểm tra SL/TP vị thế gốc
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

                # Thoát pyramid leg riêng lẻ nếu chỉ chạm SL của pyramid mà không chạm SL gốc
                if not exit_triggered and open_pos.get("pyramid_legs"):
                    spread_usd = self.get_effective_spread(row, ts)
                    slippage = self.slippage_usd
                    remaining_legs = []
                    for pyr in open_pos["pyramid_legs"]:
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
                            if pos_side == "BUY":
                                exec_pyr_exit = pyr_exit_price - slippage
                            else:
                                exec_pyr_exit = pyr_exit_price + spread_usd + slippage

                            pyr_gross = (
                                (exec_pyr_exit - pyr["exec_entry_price"]) * pyr["units"]
                                if pos_side == "BUY"
                                else (pyr["exec_entry_price"] - exec_pyr_exit) * pyr["units"]
                            )
                            pyr_net = pyr_gross - pyr["accumulated_swap_cost"]
                            current_equity += pyr_net

                            trades.append(GoldTradeRecord(
                                entry_time=pyr["entry_time"],
                                exit_time=ts,
                                symbol="XAUUSD",
                                side=pos_side,
                                entry_price=pyr["exec_entry_price"],
                                exit_price=exec_pyr_exit,
                                lots=pyr["lots"],
                                units=pyr["units"],
                                gross_pnl=pyr_gross + pyr["entry_spread_cost"] + pyr["entry_slippage_cost"],
                                spread_cost=pyr["entry_spread_cost"] + (spread_usd * pyr["units"] if pos_side == "SELL" else 0.0),
                                slippage_cost=pyr["entry_slippage_cost"] + (slippage * pyr["units"]),
                                swap_cost=pyr["accumulated_swap_cost"],
                                net_pnl=pyr_net,
                                net_pnl_pct=(pyr_net / current_equity) * 100.0,
                                exit_reason="PYRAMID_STOP_LOSS",
                                is_pyramid=True,
                                pyramid_level=pyr.get("tier", 1)
                            ))
                        else:
                            remaining_legs.append(pyr)
                    open_pos["pyramid_legs"] = remaining_legs
                    open_pos["pyramid_leg"] = remaining_legs[0] if remaining_legs else None

                # Nếu vị thế gốc thoát -> Đóng cả vị thế gốc và toàn bộ pyramid legs (nếu còn)
                if exit_triggered:
                    spread_usd = self.get_effective_spread(row, ts)
                    slippage = self.slippage_usd
                    if pos_side == "BUY":
                        exec_exit_price = exit_price - slippage
                    else:
                        exec_exit_price = exit_price + spread_usd + slippage

                    gross_pnl = (
                        (exec_exit_price - open_pos["exec_entry_price"]) * open_pos["units"]
                        if pos_side == "BUY"
                        else (open_pos["exec_entry_price"] - exec_exit_price) * open_pos["units"]
                    )
                    net_pnl = gross_pnl - open_pos["accumulated_swap_cost"]
                    current_equity += net_pnl

                    trades.append(GoldTradeRecord(
                        entry_time=open_pos["entry_time"],
                        exit_time=ts,
                        symbol="XAUUSD",
                        side=pos_side,
                        entry_price=open_pos["exec_entry_price"],
                        exit_price=exec_exit_price,
                        lots=open_pos["lots"],
                        units=open_pos["units"],
                        gross_pnl=gross_pnl + open_pos["entry_spread_cost"] + open_pos["entry_slippage_cost"],
                        spread_cost=open_pos["entry_spread_cost"] + (spread_usd * open_pos["units"] if pos_side == "SELL" else 0.0),
                        slippage_cost=open_pos["entry_slippage_cost"] + (slippage * open_pos["units"]),
                        swap_cost=open_pos["accumulated_swap_cost"],
                        net_pnl=net_pnl,
                        net_pnl_pct=(net_pnl / current_equity) * 100.0,
                        exit_reason=exit_reason,
                        is_pyramid=False,
                        pyramid_level=0
                    ))

                    for pyr in open_pos.get("pyramid_legs", []):
                        pyr_gross = (
                            (exec_exit_price - pyr["exec_entry_price"]) * pyr["units"]
                            if pos_side == "BUY"
                            else (pyr["exec_entry_price"] - exec_exit_price) * pyr["units"]
                        )
                        pyr_net = pyr_gross - pyr["accumulated_swap_cost"]
                        current_equity += pyr_net
                        trades.append(GoldTradeRecord(
                            entry_time=pyr["entry_time"],
                            exit_time=ts,
                            symbol="XAUUSD",
                            side=pos_side,
                            entry_price=pyr["exec_entry_price"],
                            exit_price=exec_exit_price,
                            lots=pyr["lots"],
                            units=pyr["units"],
                            gross_pnl=pyr_gross + pyr["entry_spread_cost"] + pyr["entry_slippage_cost"],
                            spread_cost=pyr["entry_spread_cost"] + (spread_usd * pyr["units"] if pos_side == "SELL" else 0.0),
                            slippage_cost=pyr["entry_slippage_cost"] + (slippage * pyr["units"]),
                            swap_cost=pyr["accumulated_swap_cost"],
                            net_pnl=pyr_net,
                            net_pnl_pct=(pyr_net / current_equity) * 100.0,
                            exit_reason=exit_reason,
                            is_pyramid=True,
                            pyramid_level=pyr.get("tier", 1)
                        ))

                    open_pos = None

            # 3. KIỂM TRA TÍN HIỆU TỪ NẾN TRƯỚC ĐÓ (t-1)
            if i > 0:
                prev_ts = timestamps[i - 1]
                if prev_ts in signals_df.index:
                    prev_signal = signals_df.loc[prev_ts]
                    sig = prev_signal.get("signal", "HOLD")
                    exit_long = bool(prev_signal.get("exit_long", False))
                    exit_short = bool(prev_signal.get("exit_short", False))
                    atr_val = float(prev_signal.get("atr", 0.0))

                    # 3.1. THOÁT LỆNH THEO TÍN HIỆU CHIẾN LƯỢC (SIGNAL_EXIT / SESSION_CLOSE)
                    if open_pos is not None:
                        should_exit = False
                        reason = ""
                        if open_pos["side"] == "BUY" and exit_long:
                            should_exit = True
                            reason = "SIGNAL_EXIT"
                        elif open_pos["side"] == "SELL" and exit_short:
                            should_exit = True
                            reason = "SIGNAL_EXIT"
                        elif prev_signal.get("session_close", False):
                            should_exit = True
                            reason = "SESSION_CLOSE"

                        if should_exit:
                            spread_usd = self.get_effective_spread(row, ts)
                            slippage = self.slippage_usd
                            exec_exit_price = (
                                bar_open - slippage if open_pos["side"] == "BUY"
                                else bar_open + spread_usd + slippage
                            )
                            gross_pnl = (
                                (exec_exit_price - open_pos["exec_entry_price"]) * open_pos["units"]
                                if open_pos["side"] == "BUY"
                                else (open_pos["exec_entry_price"] - exec_exit_price) * open_pos["units"]
                            )
                            net_pnl = gross_pnl - open_pos["accumulated_swap_cost"]
                            current_equity += net_pnl

                            trades.append(GoldTradeRecord(
                                entry_time=open_pos["entry_time"],
                                exit_time=ts,
                                symbol="XAUUSD",
                                side=open_pos["side"],
                                entry_price=open_pos["exec_entry_price"],
                                exit_price=exec_exit_price,
                                lots=open_pos["lots"],
                                units=open_pos["units"],
                                gross_pnl=gross_pnl + open_pos["entry_spread_cost"] + open_pos["entry_slippage_cost"],
                                spread_cost=open_pos["entry_spread_cost"] + (spread_usd * open_pos["units"] if open_pos["side"] == "SELL" else 0.0),
                                slippage_cost=open_pos["entry_slippage_cost"] + (slippage * open_pos["units"]),
                                swap_cost=open_pos["accumulated_swap_cost"],
                                net_pnl=net_pnl,
                                net_pnl_pct=(net_pnl / current_equity) * 100.0,
                                exit_reason=reason,
                                is_pyramid=False
                            ))

                            for pyr in open_pos.get("pyramid_legs", []):
                                pyr_gross = (
                                    (exec_exit_price - pyr["exec_entry_price"]) * pyr["units"]
                                    if open_pos["side"] == "BUY"
                                    else (pyr["exec_entry_price"] - exec_exit_price) * pyr["units"]
                                )
                                pyr_net = pyr_gross - pyr["accumulated_swap_cost"]
                                current_equity += pyr_net
                                trades.append(GoldTradeRecord(
                                    entry_time=pyr["entry_time"],
                                    exit_time=ts,
                                    symbol="XAUUSD",
                                    side=open_pos["side"],
                                    entry_price=pyr["exec_entry_price"],
                                    exit_price=exec_exit_price,
                                    lots=pyr["lots"],
                                    units=pyr["units"],
                                    gross_pnl=pyr_gross + pyr["entry_spread_cost"] + pyr["entry_slippage_cost"],
                                    spread_cost=pyr["entry_spread_cost"] + (spread_usd * pyr["units"] if open_pos["side"] == "SELL" else 0.0),
                                    slippage_cost=pyr["entry_slippage_cost"] + (slippage * pyr["units"]),
                                    swap_cost=pyr["accumulated_swap_cost"],
                                    net_pnl=pyr_net,
                                    net_pnl_pct=(pyr_net / current_equity) * 100.0,
                                    exit_reason=reason,
                                    is_pyramid=True,
                                    pyramid_level=pyr.get("tier", 1)
                                ))

                            open_pos = None

                    # 3.2. KHỚP LỆNH PYRAMID PENDING (Tại Open nến i)
                    if open_pos is not None and open_pos.get("pending_pyramid_tier", 0) > 0:
                        pending_tier = open_pos["pending_pyramid_tier"]
                        spread_usd = self.get_effective_spread(row, ts)
                        slippage = self.slippage_usd

                        if pending_tier == 1:
                            pyr_lots = max(round(open_pos["lots"] * self.pyramid_size_mult, 2), self.min_lots)
                            pyr_atr_sl_mult = self.pyramid_atr_sl_mult
                        else:  # tier == 2
                            pyr_lots = max(round(open_pos["lots"] * self.pyramid2_size_mult, 2), self.min_lots)
                            pyr_atr_sl_mult = self.pyramid2_atr_sl_mult

                        pyr_units = pyr_lots * self.contract_size

                        if open_pos["side"] == "BUY":
                            pyr_exec = bar_open + spread_usd + slippage
                            pyr_sl = pyr_exec - pyr_atr_sl_mult * atr_val
                            pyr_spread = spread_usd * pyr_units
                            pyr_slip = slippage * pyr_units
                        else:
                            pyr_exec = bar_open - slippage
                            pyr_sl = pyr_exec + pyr_atr_sl_mult * atr_val
                            pyr_spread = 0.0
                            pyr_slip = slippage * pyr_units

                        new_leg = {
                            "tier": pending_tier,
                            "entry_time": ts,
                            "exec_entry_price": pyr_exec,
                            "lots": pyr_lots,
                            "units": pyr_units,
                            "stop_loss": pyr_sl,
                            "entry_spread_cost": pyr_spread,
                            "entry_slippage_cost": pyr_slip,
                            "accumulated_swap_cost": 0.0,
                        }
                        if "pyramid_legs" not in open_pos:
                            open_pos["pyramid_legs"] = []
                        open_pos["pyramid_legs"].append(new_leg)
                        open_pos["pyramid_count"] = pending_tier
                        open_pos["pending_pyramid_tier"] = 0
                        open_pos["pending_pyramid"] = False
                        open_pos["pyramid_leg"] = open_pos["pyramid_legs"][0]

                    # 3.3. XỬ LÝ VÀO LỆNH GỐC MỚI (ENTRY SIGNAL)
                    allow_new_entry = True
                    if open_pos is None and sig in ("BUY", "SELL"):
                        if self.enable_vol_circuit_breaker and vol_shock_series is not None and vol_shock_series.iloc[i - 1]:
                            allow_new_entry = False

                        if allow_new_entry and self.enable_microstructure_guards:
                            from src.risk.microstructure_guards import is_rollover_window
                            if is_rollover_window(ts):
                                allow_new_entry = False
                            else:
                                _sp_check = self.get_effective_spread(row, ts)
                                if atr_val > 0 and _sp_check > 0.08 * atr_val:
                                    allow_new_entry = False

                    if open_pos is None and sig in ("BUY", "SELL") and allow_new_entry:
                        spread_usd = self.get_effective_spread(row, ts)
                        slippage = self.slippage_usd

                        if sig == "BUY":
                            exec_entry_price = bar_open + spread_usd + slippage
                            sl_multiplier = float(prev_signal.get("sl_multiplier", 3.0))
                            sl_dist = (atr_val * sl_multiplier) if atr_val > 0 else (exec_entry_price * 0.01)
                            stop_loss = exec_entry_price - sl_dist
                            tp_multiplier = float(prev_signal.get("tp_multiplier", 0.0))
                            take_profit = (exec_entry_price + (atr_val * tp_multiplier)) if tp_multiplier > 0 else 0.0
                        else:
                            exec_entry_price = bar_open - slippage
                            sl_multiplier = float(prev_signal.get("sl_multiplier", 3.0))
                            sl_dist = (atr_val * sl_multiplier) if atr_val > 0 else (exec_entry_price * 0.01)
                            stop_loss = exec_entry_price + sl_dist
                            tp_multiplier = float(prev_signal.get("tp_multiplier", 0.0))
                            take_profit = (exec_entry_price - (atr_val * tp_multiplier)) if tp_multiplier > 0 else 0.0

                        lots = self.calculate_lot_size(current_equity, exec_entry_price, stop_loss)
                        units = lots * self.contract_size

                        entry_spread_cost = spread_usd * units if sig == "BUY" else 0.0
                        entry_slippage_cost = slippage * units

                        open_pos = {
                            "symbol": "XAUUSD",
                            "side": sig,
                            "entry_time": ts,
                            "exec_entry_price": exec_entry_price,
                            "raw_entry_price": bar_open,
                            "lots": lots,
                            "units": units,
                            "stop_loss": stop_loss,
                            "take_profit": take_profit,
                            "entry_spread_cost": entry_spread_cost,
                            "entry_slippage_cost": entry_slippage_cost,
                            "accumulated_swap_cost": 0.0,
                            "initial_risk_dist": sl_dist,
                            "highest_price": bar_open,
                            "lowest_price": bar_open,
                            "prev_highest_close": bar_open,
                            "prev_lowest_close": bar_open,
                            "is_breakeven_moved": False,
                            "is_breakeven_moved_tier1": False,
                            "is_breakeven_moved_tier2": False,
                            "is_chandelier_active": False,
                            "pyramid_legs": [],
                            "pyramid_leg": None,
                            "pyramid_count": 0,
                            "pending_pyramid": False,
                            "pending_pyramid_tier": 0,
                        }

            # 4. CẬP NHẬT ALPHA V3.6/V3.7: BREAKEVEN, MULTI-STAGE PYRAMIDING & CHANDELIER STOP
            if open_pos is not None:
                open_pos["highest_price"] = max(open_pos.get("highest_price", open_pos["exec_entry_price"]), bar_high)
                open_pos["lowest_price"] = min(open_pos.get("lowest_price", open_pos["exec_entry_price"]), bar_low)

                r_dist = open_pos["initial_risk_dist"]

                # Step A: Tự động dời SL về Breakeven (+ spread + slippage) khi >= +1.5R (Tầng 1)
                if self.enable_pyramiding and not open_pos.get("is_breakeven_moved_tier1", False) and r_dist > 0:
                    r_gain = (
                        (bar_close - open_pos["exec_entry_price"]) / r_dist
                        if open_pos["side"] == "BUY"
                        else (open_pos["exec_entry_price"] - bar_close) / r_dist
                    )
                    if r_gain >= self.pyramid_r_threshold:
                        open_pos["is_breakeven_moved_tier1"] = True
                        open_pos["is_breakeven_moved"] = True
                        spread_usd = self.get_effective_spread(row, ts)
                        slippage = self.slippage_usd
                        if open_pos["side"] == "BUY":
                            be_sl = open_pos["exec_entry_price"] + spread_usd + 2.0 * slippage
                            open_pos["stop_loss"] = max(open_pos["stop_loss"], be_sl)
                        else:
                            be_sl = open_pos["exec_entry_price"] - (spread_usd + 2.0 * slippage)
                            open_pos["stop_loss"] = min(open_pos["stop_loss"], be_sl)

                # Step B: Trigger Pyramiding Tầng 1 khi đóng nến vượt đỉnh/đáy mới
                if (
                    self.enable_pyramiding
                    and open_pos.get("is_breakeven_moved_tier1", False)
                    and open_pos.get("pyramid_count", 0) == 0
                    and not open_pos.get("pending_pyramid_tier", 0)
                ):
                    if open_pos["side"] == "BUY":
                        if bar_close > open_pos.get("prev_highest_close", open_pos["exec_entry_price"]):
                            open_pos["pending_pyramid_tier"] = 1
                            open_pos["pending_pyramid"] = True
                    else:
                        if bar_close < open_pos.get("prev_lowest_close", open_pos["exec_entry_price"]):
                            open_pos["pending_pyramid_tier"] = 1
                            open_pos["pending_pyramid"] = True

                # Step C: Trigger Pyramiding Tầng 2 khi >= +2.5R và gold_max_pyramids >= 2
                if (
                    self.enable_pyramiding
                    and self.gold_max_pyramids >= 2
                    and open_pos.get("pyramid_count", 0) >= 1
                    and r_dist > 0
                ):
                    r_gain = (
                        (bar_close - open_pos["exec_entry_price"]) / r_dist
                        if open_pos["side"] == "BUY"
                        else (open_pos["exec_entry_price"] - bar_close) / r_dist
                    )
                    if r_gain >= self.pyramid2_r_threshold:
                        # Dời SL của Leg 1 về BE của Leg 1
                        if not open_pos.get("is_breakeven_moved_tier2", False):
                            open_pos["is_breakeven_moved_tier2"] = True
                            spread_usd = self.get_effective_spread(row, ts)
                            slippage = self.slippage_usd
                            for leg in open_pos.get("pyramid_legs", []):
                                if leg.get("tier") == 1:
                                    if open_pos["side"] == "BUY":
                                        be_sl_leg1 = leg["exec_entry_price"] + spread_usd + 2.0 * slippage
                                        leg["stop_loss"] = max(leg["stop_loss"], be_sl_leg1)
                                    else:
                                        be_sl_leg1 = leg["exec_entry_price"] - (spread_usd + 2.0 * slippage)
                                        leg["stop_loss"] = min(leg["stop_loss"], be_sl_leg1)

                        # Trigger nhồi Tầng 2 khi phá đỉnh/đáy mới
                        if open_pos.get("pyramid_count", 0) == 1 and not open_pos.get("pending_pyramid_tier", 0):
                            if open_pos["side"] == "BUY":
                                if bar_close > open_pos.get("prev_highest_close", open_pos["exec_entry_price"]):
                                    open_pos["pending_pyramid_tier"] = 2
                                    open_pos["pending_pyramid"] = True
                            else:
                                if bar_close < open_pos.get("prev_lowest_close", open_pos["exec_entry_price"]):
                                    open_pos["pending_pyramid_tier"] = 2
                                    open_pos["pending_pyramid"] = True

                open_pos["prev_highest_close"] = max(open_pos.get("prev_highest_close", open_pos["exec_entry_price"]), bar_close)
                open_pos["prev_lowest_close"] = min(open_pos.get("prev_lowest_close", open_pos["exec_entry_price"]), bar_close)

                # Chandelier Trailing Stop (2.0x ATR) khi đạt >= +3.0R
                if self.enable_chandelier and r_dist > 0:
                    r_gain = (
                        (bar_close - open_pos["exec_entry_price"]) / r_dist
                        if open_pos["side"] == "BUY"
                        else (open_pos["exec_entry_price"] - bar_close) / r_dist
                    )
                    if r_gain >= self.chandelier_r_threshold or open_pos.get("is_chandelier_active", False):
                        open_pos["is_chandelier_active"] = True
                        atr_now = float(row.get("atr", 0.0))
                        if atr_now > 0:
                            if open_pos["side"] == "BUY":
                                chan_sl = open_pos["highest_price"] - self.chandelier_atr_mult * atr_now
                                if self.enable_microstructure_guards:
                                    from src.risk.microstructure_guards import apply_sl_deadband
                                    open_pos["stop_loss"] = apply_sl_deadband(chan_sl, open_pos["stop_loss"], atr_now, True)
                                else:
                                    open_pos["stop_loss"] = max(open_pos["stop_loss"], chan_sl)
                                for leg in open_pos.get("pyramid_legs", []):
                                    leg["stop_loss"] = max(leg["stop_loss"], open_pos["stop_loss"])
                            else:
                                chan_sl = open_pos["lowest_price"] + self.chandelier_atr_mult * atr_now
                                if self.enable_microstructure_guards:
                                    from src.risk.microstructure_guards import apply_sl_deadband
                                    open_pos["stop_loss"] = apply_sl_deadband(chan_sl, open_pos["stop_loss"], atr_now, False)
                                else:
                                    open_pos["stop_loss"] = min(open_pos["stop_loss"], chan_sl)
                                for leg in open_pos.get("pyramid_legs", []):
                                    leg["stop_loss"] = min(leg["stop_loss"], open_pos["stop_loss"])

            # 5. GHI NHẬN EQUITY TẠI CUỐI NẾN (MARK-TO-MARKET)
            unrealized_pnl = 0.0
            if open_pos is not None:
                pos_side = open_pos["side"]
                if pos_side == "BUY":
                    unrealized_pnl = (bar_close - open_pos["exec_entry_price"]) * open_pos["units"]
                else:
                    unrealized_pnl = (open_pos["exec_entry_price"] - bar_close) * open_pos["units"]
                unrealized_pnl -= open_pos["accumulated_swap_cost"]

                for pyr in open_pos.get("pyramid_legs", []):
                    if pos_side == "BUY":
                        unrealized_pnl += (bar_close - pyr["exec_entry_price"]) * pyr["units"]
                    else:
                        unrealized_pnl += (pyr["exec_entry_price"] - bar_close) * pyr["units"]
                    unrealized_pnl -= pyr["accumulated_swap_cost"]

            bar_equity = current_equity + unrealized_pnl
            equity_records.append({
                "timestamp": ts,
                "equity": bar_equity,
                "close": bar_close,
                "in_position": open_pos is not None,
            })

        # 6. TẤT TOÁN VỊ THẾ CUỐI KỲ (END OF DATA)
        if open_pos is not None:
            last_ts = timestamps[-1]
            last_row = data.iloc[-1]
            last_close = float(last_row["close"])
            spread_usd = self.get_effective_spread(last_row, last_ts)
            slippage = self.slippage_usd

            if open_pos["side"] == "BUY":
                exec_exit_price = last_close - slippage
            else:
                exec_exit_price = last_close + spread_usd + slippage

            gross_pnl = (
                (exec_exit_price - open_pos["exec_entry_price"]) * open_pos["units"]
                if open_pos["side"] == "BUY"
                else (open_pos["exec_entry_price"] - exec_exit_price) * open_pos["units"]
            )
            net_pnl = gross_pnl - open_pos["accumulated_swap_cost"]
            current_equity += net_pnl

            trades.append(GoldTradeRecord(
                entry_time=open_pos["entry_time"],
                exit_time=last_ts,
                symbol="XAUUSD",
                side=open_pos["side"],
                entry_price=open_pos["exec_entry_price"],
                exit_price=exec_exit_price,
                lots=open_pos["lots"],
                units=open_pos["units"],
                gross_pnl=gross_pnl + open_pos["entry_spread_cost"] + open_pos["entry_slippage_cost"],
                spread_cost=open_pos["entry_spread_cost"] + (spread_usd * open_pos["units"] if open_pos["side"] == "SELL" else 0.0),
                slippage_cost=open_pos["entry_slippage_cost"] + (slippage * open_pos["units"]),
                swap_cost=open_pos["accumulated_swap_cost"],
                net_pnl=net_pnl,
                net_pnl_pct=(net_pnl / current_equity) * 100.0,
                exit_reason="END_OF_DATA",
                is_pyramid=False,
                pyramid_level=0
            ))

            for pyr in open_pos.get("pyramid_legs", []):
                pyr_gross = (
                    (exec_exit_price - pyr["exec_entry_price"]) * pyr["units"]
                    if open_pos["side"] == "BUY"
                    else (pyr["exec_entry_price"] - exec_exit_price) * pyr["units"]
                )
                pyr_net = pyr_gross - pyr["accumulated_swap_cost"]
                current_equity += pyr_net
                trades.append(GoldTradeRecord(
                    entry_time=pyr["entry_time"],
                    exit_time=last_ts,
                    symbol="XAUUSD",
                    side=open_pos["side"],
                    entry_price=pyr["exec_entry_price"],
                    exit_price=exec_exit_price,
                    lots=pyr["lots"],
                    units=pyr["units"],
                    gross_pnl=pyr_gross + pyr["entry_spread_cost"] + pyr["entry_slippage_cost"],
                    spread_cost=pyr["entry_spread_cost"] + (spread_usd * pyr["units"] if open_pos["side"] == "SELL" else 0.0),
                    slippage_cost=pyr["entry_slippage_cost"] + (slippage * pyr["units"]),
                    swap_cost=pyr["accumulated_swap_cost"],
                    net_pnl=pyr_net,
                    net_pnl_pct=(pyr_net / current_equity) * 100.0,
                    exit_reason="END_OF_DATA",
                    is_pyramid=True,
                    pyramid_level=pyr.get("tier", 1)
                ))

            open_pos = None

            if equity_records:
                equity_records[-1]["equity"] = current_equity

        equity_df = pd.DataFrame(equity_records).set_index("timestamp")

        # 7. KIỂM CHỨNG BẢO TOÀN KẾ TOÁN (ZERO-LEAK ACCOUNTING RECONCILIATION)
        total_trade_pnl = sum(t.net_pnl for t in trades)
        equity_diff = current_equity - self.initial_capital
        discrepancy = abs(equity_diff - total_trade_pnl)

        if discrepancy > 1e-4:
            raise AssertionError(
                f"LỖI KẾ TOÁN ENGINE VÀNG: Equity Diff (${equity_diff:.6f}) != Sum(Trade PnL) (${total_trade_pnl:.6f}). "
                f"Lệch: ${discrepancy:.6f}"
            )

        metrics = self._calculate_metrics(equity_df, trades)
        return metrics, equity_df, trades

    def _calculate_metrics(self, equity_df: pd.DataFrame, trades: List[GoldTradeRecord]) -> GoldBacktestMetrics:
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

        return GoldBacktestMetrics(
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
            pyramid_trades_count=pyramid_trades_count
        )
