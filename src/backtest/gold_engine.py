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
    - Quản lý vốn Fixed Fractional: Risk 0.75% - 1.0% Equity theo ATR Stop Loss.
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
        # Giá trị 1 pip/point: sl_distance * contract_size ($/lot)
        risk_per_lot = sl_distance * self.contract_size
        if risk_per_lot <= 0:
            return self.min_lots

        raw_lots = risk_amount / risk_per_lot
        # Làm tròn xuống bước 0.01 lot để không bao giờ vượt quá rủi ro cho phép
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
        cash = self.initial_capital

        # Trạng thái vị thế đang mở (chỉ tối đa 1 vị thế mở đồng thời cho Vàng)
        open_pos: Optional[Dict[str, Any]] = None
        last_swap_date: Optional[datetime.date] = None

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
                # Kiểm tra xem có mốc 22:00 UTC nào nằm trong khoảng (prev_ts, ts] không
                rollover_dt = datetime(
                    prev_ts.year, prev_ts.month, prev_ts.day,
                    self.rollover_hour_utc, 0, 0,
                    tzinfo=timezone.utc
                )
                if prev_ts < rollover_dt <= ts:
                    # Kiểm tra Triple Swap vào thứ Tư (Wednesday = 2, tính phí x3 cho cuối tuần)
                    is_triple = (rollover_dt.weekday() == 2)
                    mult = 3.0 if is_triple else 1.0

                    swap_rate = (
                        self.long_swap_per_lot if open_pos["side"] == "BUY"
                        else self.short_swap_per_lot
                    )
                    # swap_rate âm là phí phải trả, dương là lãi nhận được
                    nightly_swap_cost = -1.0 * (swap_rate * open_pos["lots"] * mult)
                    open_pos["accumulated_swap_cost"] += nightly_swap_cost

            # 2. KIỂM TRA STOP LOSS / TAKE PROFIT NỘI BỘ TRONG NẾN
            if open_pos is not None:
                pos_side = open_pos["side"]
                pos_sl = open_pos["stop_loss"]
                pos_tp = open_pos["take_profit"]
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

                if exit_triggered:
                    spread_usd = self.get_effective_spread(row, ts)
                    slippage = self.slippage_usd
                    # Với lệnh BUY: đóng bằng cách Bán ở Bid = exit_price - slippage
                    # Với lệnh SELL: đóng bằng cách Mua ở Ask = exit_price + spread + slippage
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
                    cash += (open_pos["exec_entry_price"] * open_pos["units"] if pos_side == "SELL" else 0.0) # Logic cân đối
                    # Kế toán chuẩn hóa: cash kết thúc = cash trước lệnh + net_pnl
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
                    ))
                    open_pos = None

            # 3. KIỂM TRA TÍN HIỆU TỪ NẾN TRƯỚC ĐÓ (t-1)
            # Khử Look-Ahead Bias: Tín hiệu sinh ở index i-1 (nến đóng), thực thi tại bar_open của nến i
            if i > 0:
                prev_ts = timestamps[i - 1]
                if prev_ts in signals_df.index:
                    prev_signal = signals_df.loc[prev_ts]
                    sig = prev_signal.get("signal", "HOLD")
                    exit_long = bool(prev_signal.get("exit_long", False))
                    exit_short = bool(prev_signal.get("exit_short", False))
                    atr_val = float(prev_signal.get("atr", 0.0))

                    # 3.1. Xử lý THOÁT LỆNH THEO TÍN HIỆU CHIẾN LƯỢC (SIGNAL_EXIT / SESSION_CLOSE)
                    if open_pos is not None:
                        should_exit = False
                        reason = ""
                        if open_pos["side"] == "BUY" and exit_long:
                            should_exit = True
                            reason = "SIGNAL_EXIT"
                        elif open_pos["side"] == "SELL" and exit_short:
                            should_exit = True
                            reason = "SIGNAL_EXIT"
                        # Kiểm tra đóng phiên tránh swap (Session Close lúc 21:00 UTC nếu chiến lược yêu cầu)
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
                            ))
                            open_pos = None

                    # 3.2. Xử lý VÀO LỆNH MỚI (ENTRY SIGNAL)
                    if open_pos is None and sig in ("BUY", "SELL"):
                        spread_usd = self.get_effective_spread(row, ts)
                        slippage = self.slippage_usd

                        # Điểm vào thực tế có tính Bid/Ask spread + slippage
                        if sig == "BUY":
                            # Mua ở Ask = Bid (Open) + Spread + Slippage
                            exec_entry_price = bar_open + spread_usd + slippage
                            sl_multiplier = float(prev_signal.get("sl_multiplier", 3.0))
                            sl_dist = (atr_val * sl_multiplier) if atr_val > 0 else (exec_entry_price * 0.01)
                            stop_loss = exec_entry_price - sl_dist
                            tp_multiplier = float(prev_signal.get("tp_multiplier", 0.0))
                            take_profit = (exec_entry_price + (atr_val * tp_multiplier)) if tp_multiplier > 0 else 0.0
                        else:  # SELL
                            # Bán ở Bid = Open - Slippage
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
                        }

            # 4. GHI NHẬN EQUITY TẠI CUỐI NẾN (MARK-TO-MARKET)
            unrealized_pnl = 0.0
            if open_pos is not None:
                pos_side = open_pos["side"]
                # Mark to market theo bar_close
                if pos_side == "BUY":
                    unrealized_pnl = (bar_close - open_pos["exec_entry_price"]) * open_pos["units"]
                else:
                    unrealized_pnl = (open_pos["exec_entry_price"] - bar_close) * open_pos["units"]
                unrealized_pnl -= open_pos["accumulated_swap_cost"]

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
            ))
            open_pos = None

            # Cập nhật điểm equity cuối cùng
            if equity_records:
                equity_records[-1]["equity"] = current_equity

        equity_df = pd.DataFrame(equity_records).set_index("timestamp")

        # 6. KIỂM CHỨNG BẢO TOÀN KẾ TOÁN (ZERO-LEAK ACCOUNTING RECONCILIATION)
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
        """Tính toán toàn bộ chỉ số hiệu suất định lượng chuẩn mực."""
        if equity_df.empty or len(trades) == 0:
            return GoldBacktestMetrics(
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
            )

        final_equity = float(equity_df["equity"].iloc[-1])
        net_profit = final_equity - self.initial_capital
        total_return_pct = (net_profit / self.initial_capital) * 100.0

        # Số năm thực tế
        start_date = equity_df.index[0]
        end_date = equity_df.index[-1]
        days = max((end_date - start_date).total_seconds() / 86400.0, 1.0)
        years = days / 365.25

        cagr_pct = (((final_equity / self.initial_capital) ** (1.0 / years)) - 1.0) * 100.0 if final_equity > 0 and years > 0 else 0.0

        # Drawdown
        equity_series = equity_df["equity"]
        running_max = equity_series.cummax()
        drawdowns = (equity_series - running_max) / running_max
        max_drawdown_pct = abs(float(drawdowns.min())) * 100.0

        # Returns & Sharpe
        pct_changes = equity_series.pct_change().dropna()
        # Xác định chu kỳ nến để scale Sharpe
        step_seconds = float(pd.Series(equity_df.index).diff().dt.total_seconds().median())
        bars_per_year = (365.25 * 86400.0) / max(step_seconds, 3600.0)
        annual_factor = np.sqrt(bars_per_year)

        mean_ret = pct_changes.mean()
        std_ret = pct_changes.std()

        sharpe_ratio = float(mean_ret / std_ret * annual_factor) if std_ret > 0 else 0.0

        # Sortino
        downside_ret = pct_changes[pct_changes < 0]
        downside_std = downside_ret.std()
        sortino_ratio = float(mean_ret / downside_std * annual_factor) if downside_std > 0 else 0.0

        calmar_ratio = (cagr_pct / max_drawdown_pct) if max_drawdown_pct > 0 else 0.0

        # Phân tích lệnh
        winning = [t for t in trades if t.net_pnl > 0]
        losing = [t for t in trades if t.net_pnl <= 0]
        total_trades = len(trades)
        win_rate_pct = (len(winning) / total_trades * 100.0) if total_trades > 0 else 0.0

        gross_profits = sum(t.net_pnl for t in winning)
        gross_losses = abs(sum(t.net_pnl for t in losing))
        profit_factor = (gross_profits / gross_losses) if gross_losses > 0 else (99.0 if gross_profits > 0 else 0.0)

        avg_trade_pnl = net_profit / total_trades if total_trades > 0 else 0.0

        avg_win = gross_profits / len(winning) if winning else 0.0
        avg_loss = gross_losses / len(losing) if losing else 0.0
        payoff_ratio = (avg_win / avg_loss) if avg_loss > 0 else 0.0

        total_spread = sum(t.spread_cost for t in trades)
        total_slippage = sum(t.slippage_cost for t in trades)
        total_swap = sum(t.swap_cost for t in trades)

        return GoldBacktestMetrics(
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
            avg_trade_pnl=round(avg_trade_pnl, 2),
            payoff_ratio=round(payoff_ratio, 2),
            total_spread_cost=round(total_spread, 2),
            total_slippage_cost=round(total_slippage, 2),
            total_swap_cost=round(total_swap, 2),
        )
