import sys
import os
sys.path.insert(0, os.path.abspath("."))

import pandas as pd
from scripts.research_portfolio_is import load_is_data
from src.strategies.intraday_breakout_strategy import IntradayBreakoutStrategy, IntradayStrategyParameters
from src.risk.portfolio_risk_manager import PortfolioRiskManager
from src.backtest.portfolio_engine import MultiAssetPortfolioBacktester

def diagnose():
    data_is = load_is_data()

    # Thử nghiệm cấu hình 48/24 với các bộ lọc cải tiến
    test_params = [
        # (entry_w, exit_w, macro_tf, adx_th, sl_m, tp_m, risk_pct)
        ("DC 48/24 | Macro 1D | ADX>=25 | Risk 0.75%", 48, 24, "1D", 25.0, 3.0, 8.0, 0.0075),
        ("DC 72/36 | Macro 1D | ADX>=22 | Risk 0.75%", 72, 36, "1D", 22.0, 3.0, 10.0, 0.0075),
        ("DC 72/36 | Macro 4H | ADX>=25 | Risk 0.75%", 72, 36, "4h", 25.0, 3.0, 10.0, 0.0075),
        ("DC 96/48 | Macro 1D | ADX>=22 | Risk 0.75%", 96, 48, "1D", 22.0, 3.0, 12.0, 0.0075),
        ("DC 48/24 | Macro 1D | ADX>=25 | Risk 0.50%", 48, 24, "1D", 25.0, 3.0, 8.0, 0.005),
        ("DC 72/36 | Macro 1D | ADX>=25 | Risk 0.50%", 72, 36, "1D", 25.0, 3.0, 10.0, 0.005),
        ("DC 96/48 | Macro 1D | ADX>=25 | Risk 0.75%", 96, 48, "1D", 25.0, 3.5, 12.0, 0.0075),
    ]

    for name, entry_w, exit_w, macro_tf, adx_th, sl_m, tp_m, r_pct in test_params:
        params = IntradayStrategyParameters(
            model_type="OPTION_1",
            use_macro_filter=True,
            macro_timeframe=macro_tf,
            macro_ema_period=200,
            use_adx_filter=True,
            adx_threshold=adx_th,
            donchian_entry_period=entry_w,
            donchian_exit_period=exit_w,
            atr_multiplier_sl=sl_m,
            atr_multiplier_tp=tp_m
        )
        risk = PortfolioRiskManager(
            max_risk_per_trade=r_pct,
            daily_max_drawdown=0.04,  # nới nhẹ circuit breaker lên 4% cho danh mục 5 coin
            max_open_positions=3,
            max_directional_positions=2,
            max_portfolio_leverage=2.5,
            atr_multiplier_sl=sl_m
        )
        backtester = MultiAssetPortfolioBacktester(
            strategy_factory=IntradayBreakoutStrategy(params),
            risk_manager=risk,
            initial_capital=10000.0
        )
        m, eq, tr = backtester.run(data_is)
        print(f"\n[{name}]")
        print(f"Return: {m.total_return_pct:+.2f}% | CAGR: {m.cagr_pct:.2f}% | Sharpe: {m.sharpe_ratio:.2f} | Max DD: {m.max_drawdown_pct:.2f}% | Trades: {m.total_trades} (WinRate: {m.win_rate_pct:.1f}%, PF: {m.profit_factor:.2f})")
        print("  Breakdown per asset:")
        for sym, a in m.asset_breakdown.items():
            print(f"    {sym:<8}: {a.total_trades:>4} trades | Net PnL: ${a.net_pnl:>+8.2f} | WR: {a.win_rate_pct:>4.1f}% | PF: {a.profit_factor:>4.2f}")

if __name__ == "__main__":
    diagnose()
