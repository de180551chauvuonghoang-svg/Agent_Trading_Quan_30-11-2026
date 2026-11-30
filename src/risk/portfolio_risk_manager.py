from dataclasses import dataclass
from datetime import datetime, timezone, date
from typing import Optional, Dict, List, Any
from src.core.logging import logger
from src.config.settings import settings

@dataclass
class PortfolioOrderAssessment:
    allowed: bool
    reason: str
    position_size: float
    stop_loss_price: float
    take_profit_price: float
    risk_amount_usd: float

class PortfolioRiskManager:
    """
    Trọng tài quản trị rủi ro danh mục đa tài sản (Multi-Asset Portfolio Risk Manager):
    - Rủi ro cố định mỗi lệnh: 0.75% - 1.0% Equity theo ATR Stop Loss.
    - Max Concurrent Positions: Tối đa mở cùng lúc 3 vị thế trên toàn danh mục.
    - Portfolio Heat / Max Total Leverage: Tổng Notional của tất cả vị thế <= 2.5x - 3.0x Equity.
    - Directional / Correlation Cap: Tối đa 2 lệnh cùng chiều (max 2 Long hoặc max 2 Short)
      để chống rủi ro thị trường sập đồng loạt do tương quan cao.
    - Circuit Breaker: Tự động ngắt mạch khẩn cấp khi lỗ trong ngày vượt ngưỡng (3%).
    """
    def __init__(
        self,
        max_risk_per_trade: float = 0.01,         # 1.0% rủi ro tài khoản / lệnh
        daily_max_drawdown: float = 0.03,         # 3.0% circuit breaker
        max_open_positions: int = 3,              # Tối đa 3 vị thế mở cùng lúc
        max_directional_positions: int = 2,       # Tối đa 2 vị thế cùng 1 chiều (Long hoặc Short)
        max_portfolio_leverage: float = 2.5,      # Đòn bẩy tổng danh mục tối đa 2.5x Equity
        max_single_position_leverage: float = 1.0,# Đòn bẩy danh nghĩa tối đa cho 1 vị thế (1.0x Equity)
        atr_multiplier_sl: float = 2.5,
        atr_multiplier_tp: float = 6.0
    ):
        self.max_risk_per_trade = max_risk_per_trade
        self.daily_max_drawdown = daily_max_drawdown
        self.max_open_positions = max_open_positions
        self.max_directional_positions = max_directional_positions
        self.max_portfolio_leverage = max_portfolio_leverage
        self.max_single_position_leverage = max_single_position_leverage
        self.atr_multiplier_sl = atr_multiplier_sl
        self.atr_multiplier_tp = atr_multiplier_tp

        self._current_date: date = datetime.now(timezone.utc).date()
        self._daily_starting_equity: float = 10000.0
        self._daily_realized_pnl: float = 0.0
        self._circuit_breaker_active: bool = False

    def reset_daily_metrics_if_new_day(self, current_equity: float, now: Optional[datetime] = None):
        dt = now or datetime.now(timezone.utc)
        current_day = dt.date()
        if current_day != self._current_date:
            self._current_date = current_day
            self._daily_starting_equity = current_equity
            self._daily_realized_pnl = 0.0
            self._circuit_breaker_active = False

    def record_closed_trade_pnl(self, pnl: float, current_equity: float):
        self._daily_realized_pnl += pnl
        daily_loss_pct = -self._daily_realized_pnl / self._daily_starting_equity

        if daily_loss_pct >= self.daily_max_drawdown:
            self._circuit_breaker_active = True
            logger.critical(
                f"🚨 PORTFOLIO CIRCUIT BREAKER: Lỗ trong ngày = {daily_loss_pct*100:.2f}% "
                f"(Ngưỡng: {self.daily_max_drawdown*100:.2f}%). KHÓA MỞ LỆNH TOÀN DANH MỤC 24H!"
            )

    def evaluate_order(
        self,
        symbol: str,
        side: str,
        current_price: float,
        atr: float,
        account_equity: float,
        open_positions: Dict[str, Dict[str, Any]]
    ) -> PortfolioOrderAssessment:
        """
        Đánh giá và cấp phép/từ chối mở lệnh mới trong bối cảnh toàn danh mục.
        """
        # 1. Circuit Breaker
        if self._circuit_breaker_active:
            return PortfolioOrderAssessment(
                allowed=False,
                reason="Portfolio Circuit Breaker đang kích hoạt",
                position_size=0.0,
                stop_loss_price=0.0,
                take_profit_price=0.0,
                risk_amount_usd=0.0
            )

        # 2. Không mở trùng vị thế cho cùng một symbol
        if symbol in open_positions:
            return PortfolioOrderAssessment(
                allowed=False,
                reason=f"Đang có vị thế mở cho {symbol}",
                position_size=0.0,
                stop_loss_price=0.0,
                take_profit_price=0.0,
                risk_amount_usd=0.0
            )

        # 3. Giới hạn tổng số vị thế mở đồng thời (Max Open Positions = 3)
        if len(open_positions) >= self.max_open_positions:
            return PortfolioOrderAssessment(
                allowed=False,
                reason=f"Đã đạt giới hạn tối đa vị thế mở ({self.max_open_positions})",
                position_size=0.0,
                stop_loss_price=0.0,
                take_profit_price=0.0,
                risk_amount_usd=0.0
            )

        # 4. Correlation / Directional Cap (Max 2 lệnh cùng chiều Long hoặc Short)
        current_same_side = sum(1 for pos in open_positions.values() if pos["side"] == side)
        if current_same_side >= self.max_directional_positions:
            return PortfolioOrderAssessment(
                allowed=False,
                reason=f"Đã đạt giới hạn {self.max_directional_positions} vị thế cùng chiều ({side})",
                position_size=0.0,
                stop_loss_price=0.0,
                take_profit_price=0.0,
                risk_amount_usd=0.0
            )

        # 5. Kiểm tra giá và ATR
        if atr <= 0 or current_price <= 0 or account_equity <= 0:
            return PortfolioOrderAssessment(
                allowed=False,
                reason="ATR, Giá hoặc Vốn không hợp lệ",
                position_size=0.0,
                stop_loss_price=0.0,
                take_profit_price=0.0,
                risk_amount_usd=0.0
            )

        sl_distance = atr * self.atr_multiplier_sl
        tp_distance = atr * self.atr_multiplier_tp

        if side.upper() == "BUY":
            stop_loss = current_price - sl_distance
            take_profit = current_price + tp_distance
        else:
            stop_loss = current_price + sl_distance
            take_profit = current_price - tp_distance

        # 6. Position Sizing theo ATR Risk Capital
        risk_capital = account_equity * self.max_risk_per_trade
        position_units = risk_capital / sl_distance

        # Giới hạn Notional của lệnh đơn lẻ (ví dụ <= 1.0x Equity)
        max_single_notional = account_equity * self.max_single_position_leverage
        if position_units * current_price > max_single_notional:
            position_units = max_single_notional / current_price

        # 7. Portfolio Heat / Max Total Leverage (Tổng Notional <= 2.5x - 3.5x Equity)
        current_total_notional = sum(
            (pos.get("units", 0.0) + (pos["pyramid_leg"].get("units", 0.0) if pos.get("pyramid_leg") else 0.0))
            * pos.get("current_price", pos.get("entry_price", 0.0))
            for pos in open_positions.values()
        )
        proposed_total_notional = current_total_notional + (position_units * current_price)
        max_portfolio_notional = account_equity * self.max_portfolio_leverage

        if proposed_total_notional > max_portfolio_notional:
            available_notional = max_portfolio_notional - current_total_notional
            if available_notional <= 0:
                return PortfolioOrderAssessment(
                    allowed=False,
                    reason="Tổng đòn bẩy danh mục đã chạm trần Max Portfolio Leverage",
                    position_size=0.0,
                    stop_loss_price=0.0,
                    take_profit_price=0.0,
                    risk_amount_usd=0.0
                )
            position_units = available_notional / current_price

        actual_risk_amount = position_units * sl_distance

        return PortfolioOrderAssessment(
            allowed=True,
            reason="Hợp lệ qua kiểm duyệt rủi ro danh mục",
            position_size=round(position_units, 6),
            stop_loss_price=round(stop_loss, 4),
            take_profit_price=round(take_profit, 4),
            risk_amount_usd=round(actual_risk_amount, 2)
        )
