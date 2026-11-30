from dataclasses import dataclass
from datetime import datetime, timezone, date
from typing import Optional, Tuple
from src.core.logging import logger
from src.config.settings import settings

@dataclass
class OrderRiskAssessment:
    allowed: bool
    reason: str
    position_size: float
    stop_loss_price: float
    take_profit_price: float
    risk_amount_usd: float

class RiskManager:
    """
    Trọng tài độc lập quản trị rủi ro định lượng:
    - Volatility-Targeted Position Sizing theo ATR và Fixed Fractional Risk (0.75% - 1.0% vốn).
    - Giới hạn đòn bẩy danh nghĩa tối đa (Max Notional Leverage <= 1.5x - 2.0x Equity).
    - Circuit Breaker tự ngắt khi lỗ quá 3% trong ngày.
    - Kiểm soát số lượng lệnh đồng thời (Max Concurrent Positions).
    - Tích hợp Hard News Blackout Guard.
    """
    def __init__(
        self,
        max_risk_per_trade: Optional[float] = None,
        daily_max_drawdown: Optional[float] = None,
        max_concurrent_trades: Optional[int] = None,
        atr_multiplier_sl: float = 3.0,
        atr_multiplier_tp: float = 6.0,
        max_leverage: float = 1.5,
    ):
        self.max_risk_per_trade = max_risk_per_trade if max_risk_per_trade is not None else settings.max_account_risk_per_trade
        self.daily_max_drawdown = daily_max_drawdown if daily_max_drawdown is not None else settings.daily_max_drawdown
        self.max_concurrent_trades = max_concurrent_trades if max_concurrent_trades is not None else settings.max_concurrent_trades
        self.atr_multiplier_sl = atr_multiplier_sl
        self.atr_multiplier_tp = atr_multiplier_tp
        self.max_leverage = max_leverage

        # Trạng thái theo dõi Daily Drawdown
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
        """Ghi nhận lãi/lỗ của lệnh vừa đóng để kiểm tra Circuit Breaker."""
        self._daily_realized_pnl += pnl
        daily_loss_pct = -self._daily_realized_pnl / self._daily_starting_equity

        if daily_loss_pct >= self.daily_max_drawdown:
            self._circuit_breaker_active = True
            logger.critical(
                f"🚨 CIRCUIT BREAKER TRIGGERED: Lỗ trong ngày = {daily_loss_pct*100:.2f}% "
                f"(Ngưỡng: {self.daily_max_drawdown*100:.2f}%). KHÓA MỞ LỆNH 24H!"
            )

    def evaluate_order(
        self,
        symbol: str,
        side: str,
        current_price: float,
        atr: float,
        account_equity: float,
        current_open_positions_count: int,
        is_news_blackout: bool = False
    ) -> OrderRiskAssessment:
        """
        Đánh giá và cấp phép/từ chối lệnh trước khi gửi vào Execution Layer.
        Áp dụng Volatility-Targeted Position Sizing:
        - Risk Capital = Equity * max_risk_per_trade
        - SL Distance = ATR * atr_multiplier_sl
        - Position Units = Risk Capital / SL Distance
        - Capped by Max Leverage (Units * Price <= Equity * max_leverage)
        """
        # 1. Kiểm tra Circuit Breaker
        if self._circuit_breaker_active:
            return OrderRiskAssessment(
                allowed=False,
                reason="Circuit Breaker đang kích hoạt do chạm Daily Max Drawdown",
                position_size=0.0,
                stop_loss_price=0.0,
                take_profit_price=0.0,
                risk_amount_usd=0.0
            )

        # 2. Kiểm tra Hard News Blackout
        if is_news_blackout:
            return OrderRiskAssessment(
                allowed=False,
                reason="Hard News Blackout đang kích hoạt (khung giờ tin đỏ)",
                position_size=0.0,
                stop_loss_price=0.0,
                take_profit_price=0.0,
                risk_amount_usd=0.0
            )

        # 3. Kiểm tra số vị thế mở đồng thời
        if current_open_positions_count >= self.max_concurrent_trades:
            return OrderRiskAssessment(
                allowed=False,
                reason=f"Đã đạt giới hạn số vị thế mở đồng thời ({self.max_concurrent_trades})",
                position_size=0.0,
                stop_loss_price=0.0,
                take_profit_price=0.0,
                risk_amount_usd=0.0
            )

        # 4. Tính toán Stop-Loss và Take-Profit động theo ATR
        if atr <= 0 or current_price <= 0 or account_equity <= 0:
            return OrderRiskAssessment(
                allowed=False,
                reason="ATR, Giá hiện tại hoặc Vốn không hợp lệ",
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

        # 5. Volatility-Targeted Position Sizing (Fixed Fractional Risk)
        # Giới hạn rủi ro tài khoản tối đa mỗi lệnh (ví dụ 1.0% equity)
        risk_capital = account_equity * self.max_risk_per_trade
        position_units = risk_capital / sl_distance

        # Giới hạn đòn bẩy danh nghĩa tối đa (Max Leverage, ví dụ 1.5x hoặc 2.0x)
        max_notional_allowed = account_equity * self.max_leverage
        current_notional = position_units * current_price

        if current_notional > max_notional_allowed:
            position_units = max_notional_allowed / current_price

        actual_risk_amount = position_units * sl_distance

        return OrderRiskAssessment(
            allowed=True,
            reason="Hợp lệ và đã qua kiểm duyệt rủi ro biến động (Volatility-Targeted)",
            position_size=round(position_units, 6),
            stop_loss_price=round(stop_loss, 2),
            take_profit_price=round(take_profit, 2),
            risk_amount_usd=round(actual_risk_amount, 2)
        )
