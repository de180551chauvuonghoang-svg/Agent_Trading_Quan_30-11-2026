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

class MultiAssetPortfolioBacktester:
    """
    Multi-Asset Event-Driven Portfolio Backtest Engine:
    - Đồng bộ hóa trục thời gian chung cho danh mục đa tài sản (BTC, ETH, SOL, BNB, XRP...).
    - Dùng chung 1 tài khoản vốn (Single Pool Capital), áp dụng Portfolio Risk Rules.
    - Mô phỏng chính xác chi phí: Taker Fee (0.05%), Slippage (0.03%), Funding Rate (0.01%/8h).
    - Khử hoàn toàn Look-Ahead Bias: Tín hiệu tại đóng nến t, khớp lệnh tại Open nến t+1.
    - Tất toán cưỡng bức nến cuối cùng (END_OF_DATA Mark-to-Market).
    - Đối soát kế toán 100%: Final Equity == Initial Capital + Sum(Net PnL).
    """
    def __init__(
        self,
        strategy_factory: Any,           # Hàm hoặc class tạo instance strategy cho từng asset
        risk_manager: PortfolioRiskManager,
        initial_capital: float = 10000.0,
        fee_rate: float = 0.0005,         # 0.05% Taker fee
        slippage_rate: float = 0.0003,     # 0.03% Slippage
        default_funding_rate_8h: float = 0.0001 # 0.01% mỗi 8h
    ):
        self.strategy_factory = strategy_factory
        self.risk_manager = risk_manager
        self.initial_capital = initial_capital
        self.fee_rate = fee_rate
        self.slippage_rate = slippage_rate
        self.default_funding_rate_8h = default_funding_rate_8h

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
        logger.info(f"Đã đồng bộ {len(prep_data)} tài sản trên {len(common_index)} mốc thời gian 1H chung.")

        # Reindex toàn bộ dữ liệu theo common_index
        aligned_data: Dict[str, pd.DataFrame] = {}
        for symbol in prep_data:
            aligned_data[symbol] = prep_data[symbol].reindex(common_index)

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
                    pos_val = pos["units"] * curr_close
                    if pos["side"] == "BUY":
                        funding_cost = pos_val * self.default_funding_rate_8h
                    else:
                        funding_cost = -pos_val * self.default_funding_rate_8h

                    equity -= funding_cost
                    total_funding_paid += funding_cost
                    pos["accumulated_funding"] += funding_cost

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

                    trade = PortfolioTradeRecord(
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
                        net_pnl_pct=(net_pnl / (entry_price * units)) * 100,
                        exit_reason=exit_reason
                    )
                    trades.append(trade)
                    del open_positions[symbol]

            # -------------------------------------------------------------
            # C. KIỂM TRA MỞ VỊ THẾ MỚI (Entry Check ở nến t, khớp ở t+1)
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
                                "stop_loss_price": assessment.stop_loss_price,
                                "take_profit_price": assessment.take_profit_price,
                                "current_price": exec_price
                            }

            # Lưu Equity Curve
            unrealized_pnl = 0.0
            for symbol, pos in open_positions.items():
                curr_c = aligned_data[symbol]["close"].iloc[i]
                pos["current_price"] = curr_c
                if pos["side"] == "BUY":
                    unrealized_pnl += (curr_c - pos["entry_price"]) * pos["units"]
                else:
                    unrealized_pnl += (pos["entry_price"] - curr_c) * pos["units"]

            equity_curve.append({
                "timestamp": ts,
                "equity": equity + unrealized_pnl,
                "cash": equity,
                "open_count": len(open_positions)
            })

        # -----------------------------------------------------------------
        # D. TẤT TOÁN VỊ THẾ CÒN MỞ Ở NẾN CUỐI CÙNG (END_OF_DATA Mark-to-Market)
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

            trade = PortfolioTradeRecord(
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
                net_pnl_pct=(net_pnl / (entry_price * units)) * 100,
                exit_reason="END_OF_DATA"
            )
            trades.append(trade)
            del open_positions[symbol]

        equity_curve.append({
            "timestamp": last_ts,
            "equity": equity,
            "cash": equity,
            "open_count": 0
        })

        equity_df = pd.DataFrame(equity_curve).set_index("timestamp")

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
            asset_breakdown=asset_breakdown
        )
