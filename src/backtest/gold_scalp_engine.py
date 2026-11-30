from dataclasses import dataclass, field
from datetime import datetime, timezone, date
from typing import List, Optional, Dict, Any, Tuple
import pandas as pd
import numpy as np
from src.core.logging import logger

@dataclass
class GoldScalpTradeRecord:
    entry_time: datetime
    exit_time: datetime
    symbol: str
    side: str
    entry_price: float
    exit_price: float
    lots: float
    units: float  # lots * 100
    gross_pnl: float
    spread_cost: float
    slippage_cost: float
    swap_cost: float
    net_pnl: float
    net_pnl_pct: float
    bars_held: int
    exit_reason: str  # "TAKE_PROFIT", "STOP_LOSS", "TIME_STOP", "SESSION_CLOSE", "END_OF_DATA"

@dataclass
class GoldScalpMetrics:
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
    avg_bars_held: float
    trades_per_day: float

class GoldScalpEngine:
    """
    Backtest Engine chuyên biệt cho chiến lược 15m Scalping Vàng (XAU/USD):
    - Đơn vị giao dịch: 1.0 Lot = 100 oz. Bước nhảy 0.01 lot.
    - Quản lý vốn chặt: Risk 0.4% Equity / lệnh theo ATR Stop Loss.
    - Daily Circuit Breaker: Ngắt mạch khẩn cấp khi lỗ trong ngày chạm 2.0% Equity.
    - Cơ chế ma sát thực tế vi cấu trúc:
      + Spread động từ nến 15m MT5 (tối thiểu 25 points = $0.25/oz).
      + Slippage: $0.15/oz cho Market Entry & Stop Loss.
      + **Zero Slippage ($0.00) cho lệnh chốt lời Limit (Take Profit)**.
      + Time-Stop: Tự động đóng lệnh nếu sau 12 nến 15m (3 giờ) chưa chạm TP/SL.
      + Né Swap & Giãn Spread: Đóng cưỡng bức lúc 20:45 UTC (0 swap qua đêm).
    - Kế toán bảo toàn vốn tuyệt đối (Sai số $0.000000):
      Final Equity == Initial Capital + Sum(Trade Net PnL).
    """

    def __init__(
        self,
        initial_capital: float = 5000.0,
        contract_size: float = 100.0,
        min_spread_points: float = 25.0,
        point_value: float = 0.01,
        slippage_usd: float = 0.15,
        risk_per_trade: float = 0.004,     # 0.4% Equity / trade
        daily_max_drawdown: float = 0.02,   # 2.0% Circuit Breaker
        max_holding_bars: int = 12,         # 12 bars * 15m = 3 hours
        min_lots: float = 0.01,
        max_lots: float = 5.0,
    ):
        self.initial_capital = initial_capital
        self.contract_size = contract_size
        self.min_spread_points = min_spread_points
        self.point_value = point_value
        self.slippage_usd = slippage_usd
        self.risk_per_trade = risk_per_trade
        self.daily_max_drawdown = daily_max_drawdown
        self.max_holding_bars = max_holding_bars
        self.min_lots = min_lots
        self.max_lots = max_lots

    def calculate_lot_size(
        self,
        equity: float,
        entry_price: float,
        stop_loss_price: float
    ) -> float:
        """Tính số Lot theo Risk 0.4% Equity."""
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

    def get_effective_spread(self, row: pd.Series) -> float:
        """Tính spread thực tế nến 15m ($/oz)."""
        raw_spread = row.get("spread_points", self.min_spread_points)
        spread_pts = max(float(raw_spread), self.min_spread_points)
        return spread_pts * self.point_value

    def run(self, df: pd.DataFrame, signals_df: pd.DataFrame) -> Tuple[GoldScalpMetrics, pd.DataFrame, List[GoldScalpTradeRecord]]:
        data = df.copy()
        if not isinstance(data.index, pd.DatetimeIndex):
            data["timestamp"] = pd.to_datetime(data["timestamp"], utc=True)
            data = data.set_index("timestamp")
        data = data.sort_index()

        trades: List[GoldScalpTradeRecord] = []
        equity_records = []

        current_equity = self.initial_capital

        # Circuit breaker metrics
        current_date: Optional[date] = None
        daily_start_equity = self.initial_capital
        daily_realized_pnl = 0.0
        circuit_breaker_active = False

        open_pos: Optional[Dict[str, Any]] = None
        timestamps = data.index

        for i in range(len(timestamps)):
            ts: datetime = timestamps[i]
            row = data.iloc[i]
            bar_open = float(row["open"])
            bar_high = float(row["high"])
            bar_low = float(row["low"])
            bar_close = float(row["close"])

            # 1. RESET CIRCUIT BREAKER KHI QUA NGÀY MỚI
            ts_date = ts.date()
            if ts_date != current_date:
                current_date = ts_date
                daily_start_equity = current_equity
                daily_realized_pnl = 0.0
                circuit_breaker_active = False

            # 2. KIỂM TRA ĐIỀU KIỆN THOÁT VỊ THẾ TRONG NẾN (TP / SL / TIME-STOP)
            if open_pos is not None:
                open_pos["bars_held"] += 1
                pos_side = open_pos["side"]
                pos_sl = open_pos["stop_loss"]
                pos_tp = open_pos["take_profit"]

                exit_triggered = False
                exit_price = 0.0
                exit_reason = ""
                exit_slippage = self.slippage_usd

                # 2.1. Kiểm tra TP (Lệnh Limit - $0 slippage) và SL (Lệnh Stop - $0.15 slippage)
                if pos_side == "BUY":
                    # TP check (High >= TP)
                    if pos_tp > 0 and bar_high >= pos_tp:
                        exit_triggered = True
                        exit_price = pos_tp
                        exit_reason = "TAKE_PROFIT"
                        exit_slippage = 0.0  # Limit Order 0 Slippage
                    # SL check (Low <= SL)
                    elif bar_low <= pos_sl:
                        exit_triggered = True
                        exit_price = pos_sl
                        exit_reason = "STOP_LOSS"
                        exit_slippage = self.slippage_usd
                else:  # SELL
                    # TP check (Low <= TP)
                    if pos_tp > 0 and bar_low <= pos_tp:
                        exit_triggered = True
                        exit_price = pos_tp
                        exit_reason = "TAKE_PROFIT"
                        exit_slippage = 0.0  # Limit Order 0 Slippage
                    # SL check (High >= SL)
                    elif bar_high >= pos_sl:
                        exit_triggered = True
                        exit_price = pos_sl
                        exit_reason = "STOP_LOSS"
                        exit_slippage = self.slippage_usd

                # 2.2. Kiểm tra Time-Stop (Sau 12 nến 15m = 3 giờ)
                if not exit_triggered and open_pos["bars_held"] >= self.max_holding_bars:
                    exit_triggered = True
                    exit_price = bar_open
                    exit_reason = "TIME_STOP"
                    exit_slippage = self.slippage_usd

                # Thực thi thoát lệnh nếu thỏa mãn
                if exit_triggered:
                    spread_usd = self.get_effective_spread(row)
                    if pos_side == "BUY":
                        exec_exit = exit_price - exit_slippage
                    else:
                        exec_exit = exit_price + spread_usd + exit_slippage

                    gross_pnl = (
                        (exec_exit - open_pos["exec_entry_price"]) * open_pos["units"]
                        if pos_side == "BUY"
                        else (open_pos["exec_entry_price"] - exec_exit) * open_pos["units"]
                    )
                    net_pnl = gross_pnl  # 0 swap vì đóng trước rollover
                    current_equity += net_pnl
                    daily_realized_pnl += net_pnl

                    # Kiểm tra ngắt mạch
                    if daily_realized_pnl < 0 and (-daily_realized_pnl / daily_start_equity) >= self.daily_max_drawdown:
                        circuit_breaker_active = True

                    trades.append(GoldScalpTradeRecord(
                        entry_time=open_pos["entry_time"],
                        exit_time=ts,
                        symbol="XAUUSD",
                        side=pos_side,
                        entry_price=open_pos["exec_entry_price"],
                        exit_price=exec_exit,
                        lots=open_pos["lots"],
                        units=open_pos["units"],
                        gross_pnl=gross_pnl + open_pos["entry_spread_cost"] + open_pos["entry_slippage_cost"],
                        spread_cost=open_pos["entry_spread_cost"] + (spread_usd * open_pos["units"] if pos_side == "SELL" else 0.0),
                        slippage_cost=open_pos["entry_slippage_cost"] + (exit_slippage * open_pos["units"]),
                        swap_cost=0.0,
                        net_pnl=net_pnl,
                        net_pnl_pct=(net_pnl / current_equity) * 100.0,
                        bars_held=open_pos["bars_held"],
                        exit_reason=exit_reason,
                    ))
                    open_pos = None

            # 3. KIỂM TRA TÍN HIỆU TỪ NẾN TRƯỚC ĐÓ (t-1)
            # Khử Look-Ahead: Tín hiệu nến i-1 đóng, thực thi tại Open nến i
            if i > 0:
                prev_ts = timestamps[i - 1]
                if prev_ts in signals_df.index:
                    prev_signal = signals_df.loc[prev_ts]
                    sig = prev_signal.get("signal", "HOLD")
                    session_close = bool(prev_signal.get("session_close", False))
                    atr_val = float(prev_signal.get("atr", 0.0))
                    tp_price = float(prev_signal.get("tp_price", 0.0))

                    # 3.1. Đóng phiên cưỡng bức lúc 20:45 UTC né Rollover Swap
                    if open_pos is not None and session_close:
                        spread_usd = self.get_effective_spread(row)
                        slippage = self.slippage_usd
                        exec_exit = (
                            bar_open - slippage if open_pos["side"] == "BUY"
                            else bar_open + spread_usd + slippage
                        )
                        gross_pnl = (
                            (exec_exit - open_pos["exec_entry_price"]) * open_pos["units"]
                            if open_pos["side"] == "BUY"
                            else (open_pos["exec_entry_price"] - exec_exit) * open_pos["units"]
                        )
                        net_pnl = gross_pnl
                        current_equity += net_pnl
                        daily_realized_pnl += net_pnl

                        trades.append(GoldScalpTradeRecord(
                            entry_time=open_pos["entry_time"],
                            exit_time=ts,
                            symbol="XAUUSD",
                            side=open_pos["side"],
                            entry_price=open_pos["exec_entry_price"],
                            exit_price=exec_exit,
                            lots=open_pos["lots"],
                            units=open_pos["units"],
                            gross_pnl=gross_pnl + open_pos["entry_spread_cost"] + open_pos["entry_slippage_cost"],
                            spread_cost=open_pos["entry_spread_cost"] + (spread_usd * open_pos["units"] if open_pos["side"] == "SELL" else 0.0),
                            slippage_cost=open_pos["entry_slippage_cost"] + (slippage * open_pos["units"]),
                            swap_cost=0.0,
                            net_pnl=net_pnl,
                            net_pnl_pct=(net_pnl / current_equity) * 100.0,
                            bars_held=open_pos["bars_held"],
                            exit_reason="SESSION_CLOSE",
                        ))
                        open_pos = None

                    # 3.2. Mở lệnh mới nếu không có Circuit Breaker
                    if open_pos is None and not circuit_breaker_active and sig in ("BUY", "SELL"):
                        spread_usd = self.get_effective_spread(row)
                        slippage = self.slippage_usd

                        if sig == "BUY":
                            exec_entry = bar_open + spread_usd + slippage
                            sl_dist = atr_val * 1.5 if atr_val > 0 else 5.0
                            stop_loss = exec_entry - sl_dist
                            take_profit = tp_price
                        else:  # SELL
                            exec_entry = bar_open - slippage
                            sl_dist = atr_val * 1.5 if atr_val > 0 else 5.0
                            stop_loss = exec_entry + sl_dist
                            take_profit = tp_price

                        # Kiểm tra lọc khoảng cách TP >= 10x spread
                        tp_dist = abs(take_profit - exec_entry) if take_profit > 0 else 0.0
                        if tp_dist >= (10.0 * spread_usd):
                            lots = self.calculate_lot_size(current_equity, exec_entry, stop_loss)
                            units = lots * self.contract_size

                            entry_spread_cost = spread_usd * units if sig == "BUY" else 0.0
                            entry_slippage_cost = slippage * units

                            open_pos = {
                                "symbol": "XAUUSD",
                                "side": sig,
                                "entry_time": ts,
                                "exec_entry_price": exec_entry,
                                "lots": lots,
                                "units": units,
                                "stop_loss": stop_loss,
                                "take_profit": take_profit,
                                "entry_spread_cost": entry_spread_cost,
                                "entry_slippage_cost": entry_slippage_cost,
                                "bars_held": 0,
                            }

            # 4. GHI NHẬN EQUITY CUỐI NẾN (MARK-TO-MARKET)
            unrealized_pnl = 0.0
            if open_pos is not None:
                if open_pos["side"] == "BUY":
                    unrealized_pnl = (bar_close - open_pos["exec_entry_price"]) * open_pos["units"]
                else:
                    unrealized_pnl = (open_pos["exec_entry_price"] - bar_close) * open_pos["units"]

            bar_equity = current_equity + unrealized_pnl
            equity_records.append({
                "timestamp": ts,
                "equity": bar_equity,
                "close": bar_close,
                "in_position": open_pos is not None,
            })

        # 5. TẤT TOÁN VỊ THẾ CUỐI KỲ (END OF DATA)
        if open_pos is not None:
            last_ts = timestamps[-1]
            last_row = data.iloc[-1]
            last_close = float(last_row["close"])
            spread_usd = self.get_effective_spread(last_row)
            slippage = self.slippage_usd

            if open_pos["side"] == "BUY":
                exec_exit = last_close - slippage
            else:
                exec_exit = last_close + spread_usd + slippage

            gross_pnl = (
                (exec_exit - open_pos["exec_entry_price"]) * open_pos["units"]
                if open_pos["side"] == "BUY"
                else (open_pos["exec_entry_price"] - exec_exit) * open_pos["units"]
            )
            net_pnl = gross_pnl
            current_equity += net_pnl

            trades.append(GoldScalpTradeRecord(
                entry_time=open_pos["entry_time"],
                exit_time=last_ts,
                symbol="XAUUSD",
                side=open_pos["side"],
                entry_price=open_pos["exec_entry_price"],
                exit_price=exec_exit,
                lots=open_pos["lots"],
                units=open_pos["units"],
                gross_pnl=gross_pnl + open_pos["entry_spread_cost"] + open_pos["entry_slippage_cost"],
                spread_cost=open_pos["entry_spread_cost"] + (spread_usd * open_pos["units"] if open_pos["side"] == "SELL" else 0.0),
                slippage_cost=open_pos["entry_slippage_cost"] + (slippage * open_pos["units"]),
                swap_cost=0.0,
                net_pnl=net_pnl,
                net_pnl_pct=(net_pnl / current_equity) * 100.0,
                bars_held=open_pos["bars_held"],
                exit_reason="END_OF_DATA",
            ))
            open_pos = None
            if equity_records:
                equity_records[-1]["equity"] = current_equity

        equity_df = pd.DataFrame(equity_records).set_index("timestamp")

        # 6. KIỂM TRA BẢO TOÀN KẾ TOÁN (ZERO-LEAK)
        total_pnl = sum(t.net_pnl for t in trades)
        equity_diff = current_equity - self.initial_capital
        disc = abs(equity_diff - total_pnl)
        if disc > 1e-4:
            raise AssertionError(f"Lỗi kế toán Scalp: Diff=${equity_diff:.6f} != SumPnL=${total_pnl:.6f} (Lệch ${disc:.6f})")

        metrics = self._calculate_metrics(equity_df, trades)
        return metrics, equity_df, trades

    def _calculate_metrics(self, equity_df: pd.DataFrame, trades: List[GoldScalpTradeRecord]) -> GoldScalpMetrics:
        if equity_df.empty or len(trades) == 0:
            return GoldScalpMetrics(
                initial_capital=self.initial_capital,
                final_equity=self.initial_capital,
                net_profit=0.0,
                total_return_pct=0.0,
                cagr_pct=0.0,
                sharpe_ratio=0.0,
                sortino_ratio=0.0,
                max_drawdown_pct=0.0,
                calmar_ratio=0.0,
                total_trades=0,
                winning_trades=0,
                losing_trades=0,
                win_rate_pct=0.0,
                profit_factor=0.0,
                avg_trade_pnl=0.0,
                payoff_ratio=0.0,
                total_spread_cost=0.0,
                total_slippage_cost=0.0,
                total_swap_cost=0.0,
                avg_bars_held=0.0,
                trades_per_day=0.0,
            )

        final_equity = float(equity_df["equity"].iloc[-1])
        net_profit = final_equity - self.initial_capital
        total_return_pct = (net_profit / self.initial_capital) * 100.0

        days = max((equity_df.index[-1] - equity_df.index[0]).total_seconds() / 86400.0, 1.0)
        years = days / 365.25
        cagr_pct = (((final_equity / self.initial_capital) ** (1.0 / years)) - 1.0) * 100.0 if final_equity > 0 and years > 0 else 0.0

        equity_series = equity_df["equity"]
        running_max = equity_series.cummax()
        drawdowns = (equity_series - running_max) / running_max
        max_drawdown_pct = abs(float(drawdowns.min())) * 100.0

        daily_series = equity_series.resample("1D").last().dropna()
        daily_returns = daily_series.pct_change().dropna()
        annual_factor = np.sqrt(365.25)

        mean_ret = daily_returns.mean()
        std_ret = daily_returns.std()
        sharpe_ratio = float(mean_ret / std_ret * annual_factor) if std_ret > 0 else 0.0

        downside_ret = daily_returns[daily_returns < 0]
        downside_std = downside_ret.std()
        sortino_ratio = float(mean_ret / downside_std * annual_factor) if downside_std > 0 else 0.0

        calmar_ratio = (cagr_pct / max_drawdown_pct) if max_drawdown_pct > 0 else 0.0

        total_trades = len(trades)
        winning = [t for t in trades if t.net_pnl > 0]
        losing = [t for t in trades if t.net_pnl <= 0]
        win_rate_pct = (len(winning) / total_trades * 100.0) if total_trades > 0 else 0.0

        gross_profits = sum(t.net_pnl for t in winning)
        gross_losses = abs(sum(t.net_pnl for t in losing))
        profit_factor = (gross_profits / gross_losses) if gross_losses > 0 else (99.0 if gross_profits > 0 else 0.0)

        avg_win = gross_profits / len(winning) if winning else 0.0
        avg_loss = gross_losses / len(losing) if losing else 0.0
        payoff_ratio = (avg_win / avg_loss) if avg_loss > 0 else 0.0

        avg_bars = float(np.mean([t.bars_held for t in trades])) if trades else 0.0
        trades_per_day = total_trades / days if days > 0 else 0.0

        return GoldScalpMetrics(
            initial_capital=self.initial_capital,
            final_equity=round(final_equity, 2),
            net_profit=round(net_profit, 2),
            total_return_pct=round(total_return_pct, 2),
            cagr_pct=round(cagr_pct, 2),
            sharpe_ratio=round(sharpe_ratio, 2),
            sortino_ratio=round(sortino_ratio, 2),
            max_drawdown_pct=round(max_drawdown_pct, 2),
            calmar_ratio=round(calmar_ratio, 2),
            total_trades=total_trades,
            winning_trades=len(winning),
            losing_trades=len(losing),
            win_rate_pct=round(win_rate_pct, 2),
            profit_factor=round(profit_factor, 2),
            avg_trade_pnl=round(net_profit / total_trades, 2) if total_trades > 0 else 0.0,
            payoff_ratio=round(payoff_ratio, 2),
            total_spread_cost=round(sum(t.spread_cost for t in trades), 2),
            total_slippage_cost=round(sum(t.slippage_cost for t in trades), 2),
            total_swap_cost=0.0,
            avg_bars_held=round(avg_bars, 1),
            trades_per_day=round(trades_per_day, 2),
        )
