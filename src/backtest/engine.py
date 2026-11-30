from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import List, Optional, Dict, Any, Tuple
import pandas as pd
import numpy as np
from src.core.logging import logger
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
    gross_pnl: float
    fee_paid: float
    funding_paid: float
    net_pnl: float
    net_pnl_pct: float
    exit_reason: str

@dataclass
class BacktestMetrics:
    initial_capital: float
    final_equity: float
    net_profit: float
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
    total_fees_paid: float
    total_funding_paid: float

class EventDrivenBacktester:
    """
    Event-Driven Backtest Engine chuẩn mực quỹ định lượng:
    - Khử hoàn toàn Look-Ahead Bias: Tín hiệu sinh ở nến t (closed), khớp lệnh ở Open nến t+1.
    - Đối soát kế toán 100%: Final Equity == Initial Capital + Sum(Trade Net PnL).
    - Tự động tất toán vị thế còn mở ở nến cuối cùng (Mark-to-Market tại nến kết thúc).
    - Mô phỏng chính xác Funding Rate chu kỳ 8H (00:00, 08:00, 16:00 UTC) cho Futures.
    - Khấu trừ đầy đủ phí Maker/Taker và Slippage trên từng chiều giao dịch.
    - Hỗ trợ Dynamic ATR Stop Loss, Take Profit và Exit Channels (Donchian / Regime).
    """
    def __init__(
        self,
        strategy: Any,
        risk_manager: RiskManager,
        initial_capital: float = 10000.0,
        fee_rate: float = 0.0005,       # 0.05% Taker fee
        slippage_rate: float = 0.0003,   # 0.03% Slippage
        default_funding_rate_8h: float = 0.0001 # 0.01% mỗi 8h (chuẩn Binance Futures)
    ):
        self.strategy = strategy
        self.risk_manager = risk_manager
        self.initial_capital = initial_capital
        self.fee_rate = fee_rate
        self.slippage_rate = slippage_rate
        self.default_funding_rate_8h = default_funding_rate_8h

    def run(self, df: pd.DataFrame, symbol: str = "BTCUSDT") -> Tuple[BacktestMetrics, pd.DataFrame, List[TradeRecord]]:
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
        exit_longs = data["exit_long"].values if "exit_long" in data.columns else np.zeros(len(data), dtype=bool)
        exit_shorts = data["exit_short"].values if "exit_short" in data.columns else np.zeros(len(data), dtype=bool)

        total_funding_paid = 0.0
        total_fees_paid = 0.0

        for i in range(len(data) - 1):
            ts = timestamps[i]
            next_ts = timestamps[i + 1]
            next_open = opens[i + 1]
            next_high = highs[i + 1]
            next_low = lows[i + 1]

            # Cập nhật ngày mới cho Risk Manager
            self.risk_manager.reset_daily_metrics_if_new_day(current_equity=equity, now=ts)

            # -------------------------------------------------------------
            # A. TÍNH TOÁN FUNDING RATE (Mỗi chu kỳ 8H: 00:00, 08:00, 16:00 UTC)
            # -------------------------------------------------------------
            if current_position is not None:
                if ts.hour in (0, 8, 16):
                    pos_val = current_position["units"] * closes[i]
                    if current_position["side"] == "BUY":
                        funding_cost = pos_val * self.default_funding_rate_8h
                    else:
                        funding_cost = -pos_val * self.default_funding_rate_8h

                    equity -= funding_cost
                    total_funding_paid += funding_cost
                    current_position["accumulated_funding"] += funding_cost

            # -------------------------------------------------------------
            # B. KIỂM TRA ĐÓNG / ĐẢO CHIỀU VỊ THẾ HIỆN TẠI (Exit Check trên nến t+1)
            # -------------------------------------------------------------
            if current_position is not None:
                side = current_position["side"]
                entry_price = current_position["entry_price"]
                units = current_position["units"]
                entry_fee = current_position["entry_fee"]
                accumulated_funding = current_position["accumulated_funding"]
                sl_price = current_position.get("stop_loss_price")
                tp_price = current_position.get("take_profit_price")

                exit_triggered = False
                exit_price = 0.0
                exit_reason = ""

                if side == "BUY":
                    # 1. Stop Loss
                    if sl_price is not None and next_low <= sl_price:
                        exit_price = min(next_open, sl_price) * (1 - self.slippage_rate)
                        exit_triggered = True
                        exit_reason = "STOP_LOSS"
                    # 2. Take Profit
                    elif tp_price is not None and next_high >= tp_price:
                        exit_price = tp_price * (1 - self.slippage_rate)
                        exit_triggered = True
                        exit_reason = "TAKE_PROFIT"
                    # 3. Strategy Channel Exit Signal (Donchian / Regime)
                    elif exit_longs[i]:
                        exit_price = next_open * (1 - self.slippage_rate)
                        exit_triggered = True
                        exit_reason = "CHANNEL_EXIT"
                    # 4. Reversal to Short
                    elif signals[i] == "SELL":
                        exit_price = next_open * (1 - self.slippage_rate)
                        exit_triggered = True
                        exit_reason = "REVERSAL"

                elif side == "SELL":
                    # 1. Stop Loss
                    if sl_price is not None and next_high >= sl_price:
                        exit_price = max(next_open, sl_price) * (1 + self.slippage_rate)
                        exit_triggered = True
                        exit_reason = "STOP_LOSS"
                    # 2. Take Profit
                    elif tp_price is not None and next_low <= tp_price:
                        exit_price = tp_price * (1 + self.slippage_rate)
                        exit_triggered = True
                        exit_reason = "TAKE_PROFIT"
                    # 3. Strategy Channel Exit Signal (Donchian / Regime)
                    elif exit_shorts[i]:
                        exit_price = next_open * (1 + self.slippage_rate)
                        exit_triggered = True
                        exit_reason = "CHANNEL_EXIT"
                    # 4. Reversal to Long
                    elif signals[i] == "BUY":
                        exit_price = next_open * (1 + self.slippage_rate)
                        exit_triggered = True
                        exit_reason = "REVERSAL"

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

                    trade = TradeRecord(
                        entry_time=current_position["entry_time"],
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
                        net_pnl_pct=(net_pnl / (entry_price * units)) * 100,
                        exit_reason=exit_reason
                    )
                    trades.append(trade)
                    current_position = None

            # -------------------------------------------------------------
            # C. KIỂM TRA MỞ VỊ THẾ MỚI (Entry Check ở nến t, khớp ở t+1)
            # -------------------------------------------------------------
            if current_position is None and i > 50:
                sig = signals[i]
                atr = atrs[i]

                if sig in ("BUY", "SELL") and not np.isnan(atr):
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
                        units = risk_assessment.position_size
                        if sig == "BUY":
                            exec_price = next_open * (1 + self.slippage_rate)
                        else:
                            exec_price = next_open * (1 - self.slippage_rate)

                        entry_fee = exec_price * units * self.fee_rate
                        equity -= entry_fee

                        current_position = {
                            "entry_time": next_ts,
                            "side": sig,
                            "entry_price": exec_price,
                            "units": units,
                            "entry_fee": entry_fee,
                            "accumulated_funding": 0.0,
                            "stop_loss_price": risk_assessment.stop_loss_price,
                            "take_profit_price": risk_assessment.take_profit_price
                        }

            # Lưu Equity Curve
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

        # -----------------------------------------------------------------
        # D. TẤT TOÁN VỊ THẾ CÒN MỞ Ở NẾN CUỐI CÙNG (Mark-to-Market Liquidation)
        # -----------------------------------------------------------------
        if current_position is not None:
            last_ts = timestamps[-1]
            last_close = closes[-1]
            side = current_position["side"]
            entry_price = current_position["entry_price"]
            units = current_position["units"]
            entry_fee = current_position["entry_fee"]
            accumulated_funding = current_position["accumulated_funding"]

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

            trade = TradeRecord(
                entry_time=current_position["entry_time"],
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
                net_pnl_pct=(net_pnl / (entry_price * units)) * 100,
                exit_reason="END_OF_DATA"
            )
            trades.append(trade)
            current_position = None

        equity_curve.append({
            "timestamp": timestamps[-1],
            "equity": equity,
            "cash": equity
        })

        equity_df = pd.DataFrame(equity_curve).set_index("timestamp")

        # Tính toán báo cáo chỉ số định lượng
        metrics = self._calculate_metrics(df, equity_df, trades, total_fees_paid, total_funding_paid)
        return metrics, equity_df, trades

    def _calculate_metrics(
        self,
        raw_df: pd.DataFrame,
        equity_df: pd.DataFrame,
        trades: List[TradeRecord],
        total_fees_paid: float,
        total_funding_paid: float
    ) -> BacktestMetrics:
        final_equity = equity_df["equity"].iloc[-1]
        net_profit = final_equity - self.initial_capital
        total_return_pct = (net_profit / self.initial_capital) * 100.0

        # Benchmark Buy & Hold
        first_price = raw_df["close"].iloc[0]
        last_price = raw_df["close"].iloc[-1]
        benchmark_return_pct = ((last_price - first_price) / first_price) * 100.0

        # Số năm thực tế
        start_date = equity_df.index[0]
        end_date = equity_df.index[-1]
        duration_days = (end_date - start_date).total_seconds() / 86400.0
        duration_years = max(duration_days / 365.25, 0.01)

        cagr_pct = (((final_equity / self.initial_capital) ** (1.0 / duration_years)) - 1.0) * 100.0

        # Lợi nhuận theo chu kỳ nến để tính Sharpe & Sortino (khung nến resampled)
        returns = equity_df["equity"].pct_change().dropna()
        # Chuẩn hóa về chu kỳ năm (4H thì 1 ngày có 6 nến, 1 năm ~ 2190 nến)
        annual_factor = np.sqrt(2190)

        mean_return = returns.mean()
        std_return = returns.std()
        sharpe_ratio = (mean_return / (std_return + 1e-9)) * annual_factor if std_return > 0 else 0.0

        negative_returns = returns[returns < 0]
        downside_std = negative_returns.std()
        sortino_ratio = (mean_return / (downside_std + 1e-9)) * annual_factor if downside_std > 0 else 0.0

        # Max Drawdown
        running_max = equity_df["equity"].cummax()
        drawdown = (equity_df["equity"] - running_max) / running_max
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

        return BacktestMetrics(
            initial_capital=self.initial_capital,
            final_equity=final_equity,
            net_profit=net_profit,
            total_return_pct=total_return_pct,
            benchmark_return_pct=benchmark_return_pct,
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
            total_funding_paid=total_funding_paid
        )
