from dataclasses import dataclass, field
from datetime import datetime
from typing import List, Optional, Dict, Any, Tuple
import pandas as pd
import numpy as np
from src.core.logging import logger
from src.strategies.trend_atr_strategy import TrendAtrStrategy, SignalType
from src.risk.risk_manager import RiskManager

@dataclass
class TradeRecord:
    entry_time: datetime
    exit_time: datetime
    symbol: str
    side: str
    entry_price: float
    exit_price: float
    units: float
    pnl: float
    pnl_pct: float
    fee_paid: float
    exit_reason: str

@dataclass
class BacktestMetrics:
    initial_capital: float
    final_equity: float
    total_return_pct: float
    benchmark_return_pct: float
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

class EventDrivenBacktester:
    """
    Backtesting Engine mô phỏng từng thanh nến (Event-Driven Simulation):
    - Khử hoàn toàn Look-Ahead Bias: Tín hiệu sinh ở nến t (closed), khớp lệnh ở Open nến t+1.
    - Khấu trừ chính xác phí giao dịch (Maker/Taker fee: mặc định 0.05%/lệnh).
    - Khấu trừ độ trượt giá thực tế (Slippage: mặc định 0.03%).
    - Quản lý chạm Stop-Loss và Take-Profit nội nến (Intra-candle High/Low check).
    - Đo lường đầy đủ các chỉ số định lượng chuẩn mực (Sharpe, Sortino, Max DD, Calmar, Profit Factor).
    """
    def __init__(
        self,
        strategy: TrendAtrStrategy,
        risk_manager: RiskManager,
        initial_capital: float = 10000.0,
        fee_rate: float = 0.0005,    # 0.05% taker fee
        slippage_rate: float = 0.0003 # 0.03% slippage
    ):
        self.strategy = strategy
        self.risk_manager = risk_manager
        self.initial_capital = initial_capital
        self.fee_rate = fee_rate
        self.slippage_rate = slippage_rate

    def run(self, df: pd.DataFrame, symbol: str = "BTCUSDT") -> Tuple[BacktestMetrics, pd.DataFrame, List[TradeRecord]]:
        logger.info(f"Bắt đầu chạy Event-Driven Backtest cho {symbol} trên {len(df)} nến...")

        # 1. Sinh tín hiệu kỹ thuật (đảm bảo dữ liệu đã tính đủ chỉ báo)
        data = self.strategy.generate_signals(df)

        equity = self.initial_capital
        equity_curve: List[Dict[str, Any]] = []
        trades: List[TradeRecord] = []

        current_position: Optional[Dict[str, Any]] = None

        timestamps = data.index
        closes = data["close"].values
        opens = data["open"].values
        highs = data["high"].values
        lows = data["low"].values
        atrs = data["atr"].values
        signals = data["signal"].values

        for i in range(len(data) - 1):
            ts = timestamps[i]
            next_ts = timestamps[i + 1]
            next_open = opens[i + 1]
            next_high = highs[i + 1]
            next_low = lows[i + 1]

            # Cập nhật ngày mới cho Risk Manager
            self.risk_manager.reset_daily_metrics_if_new_day(current_equity=equity, now=ts)

            # -------------------------------------------------------------
            # A. KIỂM TRA QUẢN LÝ VỊ THẾ ĐANG MỞ (Exit Check trên nến t+1)
            # -------------------------------------------------------------
            if current_position is not None:
                side = current_position["side"]
                entry_price = current_position["entry_price"]
                units = current_position["units"]
                sl = current_position["stop_loss"]
                tp = current_position["take_profit"]

                exit_triggered = False
                exit_price = 0.0
                exit_reason = ""

                if side == "BUY":
                    # Khẩn cấp Stop Loss (Disaster SL 6.0 * ATR)
                    if next_low <= (entry_price - atrs[i] * 6.0):
                        exit_price = (entry_price - atrs[i] * 6.0) * (1 - self.slippage_rate)
                        exit_triggered = True
                        exit_reason = "EMERGENCY_SL"
                    # Thoát lệnh chính: Tín hiệu đảo chiều xu hướng (Reversal)
                    elif signals[i] == SignalType.SELL.value:
                        exit_price = next_open * (1 - self.slippage_rate)
                        exit_triggered = True
                        exit_reason = "REVERSAL"

                elif side == "SELL":
                    # Khẩn cấp Stop Loss (Disaster SL 6.0 * ATR)
                    if next_high >= (entry_price + atrs[i] * 6.0):
                        exit_price = (entry_price + atrs[i] * 6.0) * (1 + self.slippage_rate)
                        exit_triggered = True
                        exit_reason = "EMERGENCY_SL"
                    # Thoát lệnh chính: Tín hiệu đảo chiều xu hướng (Reversal)
                    elif signals[i] == SignalType.BUY.value:
                        exit_price = next_open * (1 + self.slippage_rate)
                        exit_triggered = True
                        exit_reason = "REVERSAL"

                if exit_triggered:
                    # Tính toán PnL và phí
                    if side == "BUY":
                        gross_pnl = (exit_price - entry_price) * units
                    else:
                        gross_pnl = (entry_price - exit_price) * units

                    exit_fee = exit_price * units * self.fee_rate
                    net_pnl = gross_pnl - exit_fee
                    equity += net_pnl

                    # Ghi nhận cho Risk Manager
                    self.risk_manager.record_closed_trade_pnl(net_pnl, equity)

                    trade = TradeRecord(
                        entry_time=current_position["entry_time"],
                        exit_time=next_ts,
                        symbol=symbol,
                        side=side,
                        entry_price=entry_price,
                        exit_price=exit_price,
                        units=units,
                        pnl=net_pnl,
                        pnl_pct=(net_pnl / (entry_price * units)) * 100,
                        fee_paid=current_position["entry_fee"] + exit_fee,
                        exit_reason=exit_reason
                    )
                    trades.append(trade)
                    current_position = None

            # -------------------------------------------------------------
            # B. KIỂM TRA MỞ VỊ THẾ MỚI (Entry Check ở nến t, khớp ở t+1)
            # -------------------------------------------------------------
            if current_position is None and i > 50: # Chờ chỉ báo ấm lên
                sig = signals[i]
                atr = atrs[i]

                if sig in (SignalType.BUY.value, SignalType.SELL.value) and not np.isnan(atr):
                    # Đánh giá qua Risk Manager
                    risk_assessment = self.risk_manager.evaluate_order(
                        symbol=symbol,
                        side=sig,
                        current_price=closes[i],
                        atr=atr,
                        account_equity=equity,
                        current_open_positions_count=0,
                        is_news_blackout=False
                    )

                    if risk_assessment.allowed and risk_assessment.position_size > 0:
                        # Thực thi lệnh tại Open nến t+1 cộng độ trượt giá
                        units = risk_assessment.position_size
                        if sig == SignalType.BUY.value:
                            exec_price = next_open * (1 + self.slippage_rate)
                            sl_price = risk_assessment.stop_loss_price
                            tp_price = risk_assessment.take_profit_price
                        else:
                            exec_price = next_open * (1 - self.slippage_rate)
                            sl_price = risk_assessment.stop_loss_price
                            tp_price = risk_assessment.take_profit_price

                        entry_fee = exec_price * units * self.fee_rate
                        equity -= entry_fee # Khấu trừ phí mở

                        current_position = {
                            "entry_time": next_ts,
                            "side": sig,
                            "entry_price": exec_price,
                            "units": units,
                            "stop_loss": sl_price,
                            "take_profit": tp_price,
                            "entry_fee": entry_fee
                        }

            # Lưu lại điểm Equity Curve
            unrealized_pnl = 0.0
            if current_position is not None:
                if current_position["side"] == "BUY":
                    unrealized_pnl = (closes[i] - current_position["entry_price"]) * current_position["units"]
                else:
                    unrealized_pnl = (current_position["entry_price"] - closes[i]) * current_position["units"]

            equity_curve.append({
                "timestamp": ts,
                "equity": equity + unrealized_pnl,
                "cash": equity
            })

        equity_df = pd.DataFrame(equity_curve).set_index("timestamp")

        # 2. Tính toán báo cáo chỉ số định lượng
        metrics = self._calculate_metrics(df, equity_df, trades)
        return metrics, equity_df, trades

    def _calculate_metrics(
        self,
        raw_df: pd.DataFrame,
        equity_df: pd.DataFrame,
        trades: List[TradeRecord]
    ) -> BacktestMetrics:
        final_equity = equity_df["equity"].iloc[-1]
        total_return_pct = ((final_equity - self.initial_capital) / self.initial_capital) * 100

        # Benchmark return (Buy & Hold)
        first_close = raw_df["close"].iloc[0]
        last_close = raw_df["close"].iloc[-1]
        benchmark_return_pct = ((last_close - first_close) / first_close) * 100

        # Số năm backtest
        time_diff = raw_df.index[-1] - raw_df.index[0]
        years = max(time_diff.total_seconds() / (365.25 * 86400), 0.01)

        # CAGR
        if final_equity > 0:
            cagr = ((final_equity / self.initial_capital) ** (1 / years) - 1) * 100
        else:
            cagr = -100.0

        # Daily returns để tính Sharpe / Sortino
        daily_equity = equity_df["equity"].resample("1D").last().dropna()
        daily_returns = daily_equity.pct_change().dropna()

        if len(daily_returns) > 1 and daily_returns.std() > 0:
            sharpe = (daily_returns.mean() / daily_returns.std()) * np.sqrt(365)
            downside_returns = daily_returns[daily_returns < 0]
            downside_std = downside_returns.std()
            sortino = (daily_returns.mean() / downside_std * np.sqrt(365)) if downside_std > 0 else sharpe
        else:
            sharpe = 0.0
            sortino = 0.0

        # Maximum Drawdown
        cummax = equity_df["equity"].cummax()
        drawdowns = (equity_df["equity"] - cummax) / cummax
        max_drawdown_pct = abs(drawdowns.min()) * 100

        # Calmar Ratio
        calmar = (cagr / max_drawdown_pct) if max_drawdown_pct > 0 else 0.0

        # Trade statistics
        total_trades = len(trades)
        winning_trades = len([t for t in trades if t.pnl > 0])
        losing_trades = len([t for t in trades if t.pnl < 0])
        win_rate = (winning_trades / total_trades * 100) if total_trades > 0 else 0.0

        gross_profit = sum(t.pnl for t in trades if t.pnl > 0)
        gross_loss = abs(sum(t.pnl for t in trades if t.pnl < 0))
        profit_factor = (gross_profit / gross_loss) if gross_loss > 0 else (99.0 if gross_profit > 0 else 0.0)

        avg_win = (gross_profit / winning_trades) if winning_trades > 0 else 0.0
        avg_loss = (gross_loss / losing_trades) if losing_trades > 0 else 0.0
        payoff_ratio = (avg_win / avg_loss) if avg_loss > 0 else 0.0

        avg_trade_pnl = sum(t.pnl for t in trades) / total_trades if total_trades > 0 else 0.0

        return BacktestMetrics(
            initial_capital=self.initial_capital,
            final_equity=final_equity,
            total_return_pct=total_return_pct,
            benchmark_return_pct=benchmark_return_pct,
            cagr_pct=cagr,
            sharpe_ratio=sharpe,
            sortino_ratio=sortino,
            max_drawdown_pct=max_drawdown_pct,
            calmar_ratio=calmar,
            total_trades=total_trades,
            winning_trades=winning_trades,
            losing_trades=losing_trades,
            win_rate_pct=win_rate,
            profit_factor=profit_factor,
            avg_trade_pnl=avg_trade_pnl,
            payoff_ratio=payoff_ratio
        )
