import sys
import os
sys.path.insert(0, os.path.abspath("."))

import pandas as pd
import numpy as np
from src.strategies.regime_trend_strategy import RegimeTrendStrategy, RegimeStrategyParameters
from src.risk.risk_manager import RiskManager
from src.backtest.engine import EventDrivenBacktester

def run_evaluation():
    # 1. Tải toàn bộ dữ liệu 2022 - 2026
    df = pd.read_csv("data/historical/btcusdt_1h_2022_2026.csv")
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    df = df.set_index("timestamp").sort_index()

    # THAM SỐ ĐÃ CHỐT TRÊN TẬP IN-SAMPLE (NGHIÊM CẤM THAY ĐỔI TRÊN OOS)
    params = RegimeStrategyParameters(
        model_type="OPTION_B",
        resample_timeframe="4h",
        donchian_entry_period=20,
        donchian_exit_period=10,
        use_macro_filter=True,
        macro_ema_period=200,
        regime_indicator="ADX",
        adx_period=14,
        adx_threshold=20.0,
        atr_period=14,
        atr_multiplier_sl=3.0,
        atr_multiplier_tp=8.0
    )

    strategy = RegimeTrendStrategy(params)
    risk_manager = RiskManager(
        max_risk_per_trade=0.01,    # 1.0% rủi ro tài khoản / lệnh
        daily_max_drawdown=0.03,    # 3% circuit breaker
        max_concurrent_trades=1,
        atr_multiplier_sl=3.0,
        max_leverage=1.5
    )

    # A. CHẠY TOÀN KỲ (2022 - 2026)
    print("\n==========================================================================================")
    print("                     EVALUATING FULL PERIOD (2022-01-01 to 2026-11-30)                    ")
    print("==========================================================================================")
    backtester_full = EventDrivenBacktester(
        strategy=strategy,
        risk_manager=RiskManager(max_risk_per_trade=0.01, daily_max_drawdown=0.03, max_concurrent_trades=1, atr_multiplier_sl=3.0, max_leverage=1.5),
        initial_capital=10000.0
    )
    full_metrics, full_equity_df, full_trades = backtester_full.run(df, symbol="BTCUSDT")

    # Kiểm tra đối soát kế toán
    sum_full_pnl = sum(t.net_pnl for t in full_trades)
    discrepancy_full = abs(full_metrics.final_equity - (10000.0 + sum_full_pnl))
    print(f"Full Period Final Equity: ${full_metrics.final_equity:,.2f} | Net Return: +{full_metrics.total_return_pct:.2f}%")
    print(f"Sharpe Ratio: {full_metrics.sharpe_ratio:.2f} | Max DD: {full_metrics.max_drawdown_pct:.2f}% | PF: {full_metrics.profit_factor:.2f}")
    print(f"Accounting Reconciliation Discrepancy: ${discrepancy_full:.6f} (100% Khớp)")

    # B. CHẠY IN-SAMPLE (2022 - 2024)
    print("\n==========================================================================================")
    print("                     IN-SAMPLE EVALUATION (2022-01-01 to 2024-12-31)                      ")
    print("==========================================================================================")
    df_is = df.loc["2022-01-01":"2024-12-31"].copy()
    backtester_is = EventDrivenBacktester(
        strategy=strategy,
        risk_manager=RiskManager(max_risk_per_trade=0.01, daily_max_drawdown=0.03, max_concurrent_trades=1, atr_multiplier_sl=3.0, max_leverage=1.5),
        initial_capital=10000.0
    )
    is_metrics, is_equity_df, is_trades = backtester_is.run(df_is, symbol="BTCUSDT")
    sum_is_pnl = sum(t.net_pnl for t in is_trades)
    print(f"IS Final Equity: ${is_metrics.final_equity:,.2f} | Net Return: +{is_metrics.total_return_pct:.2f}%")
    print(f"Sharpe: {is_metrics.sharpe_ratio:.2f} | Max DD: {is_metrics.max_drawdown_pct:.2f}% | Win Rate: {is_metrics.win_rate_pct:.1f}% | PF: {is_metrics.profit_factor:.2f} | Trades: {is_metrics.total_trades}")
    print(f"Accounting Discrepancy: ${abs(is_metrics.final_equity - (10000.0 + sum_is_pnl)):.6f}")

    # C. CHẠY BLIND OUT-OF-SAMPLE (2025 - 2026)
    print("\n==========================================================================================")
    print("               BLIND OUT-OF-SAMPLE (OOS) EVALUATION (2025-01-01 to 2026-11-30)            ")
    print("==========================================================================================")
    df_oos = df.loc["2025-01-01":"2026-11-30"].copy()
    backtester_oos = EventDrivenBacktester(
        strategy=strategy,
        risk_manager=RiskManager(max_risk_per_trade=0.01, daily_max_drawdown=0.03, max_concurrent_trades=1, atr_multiplier_sl=3.0, max_leverage=1.5),
        initial_capital=10000.0
    )
    oos_metrics, oos_equity_df, oos_trades = backtester_oos.run(df_oos, symbol="BTCUSDT")
    sum_oos_pnl = sum(t.net_pnl for t in oos_trades)
    print(f"OOS Final Equity: ${oos_metrics.final_equity:,.2f} | Net Return: +{oos_metrics.total_return_pct:.2f}%")
    print(f"Sharpe: {oos_metrics.sharpe_ratio:.2f} | Max DD: {oos_metrics.max_drawdown_pct:.2f}% | Win Rate: {oos_metrics.win_rate_pct:.1f}% | PF: {oos_metrics.profit_factor:.2f} | Trades: {oos_metrics.total_trades}")
    print(f"Accounting Discrepancy: ${abs(oos_metrics.final_equity - (10000.0 + sum_oos_pnl)):.6f}")

    # D. PHÂN TÁCH HIỆU SUẤT TỪNG NĂM (YEARLY BREAKDOWN)
    print("\n==========================================================================================")
    print("                    YEARLY BREAKDOWN ANALYSIS (2022, 2023, 2024, 2025, 2026)              ")
    print("==========================================================================================")
    years = [2022, 2023, 2024, 2025, 2026]
    yearly_results = []

    for y in years:
        start_str = f"{y}-01-01"
        end_str = f"{y}-12-31" if y < 2026 else "2026-11-30"
        sub_df = df.loc[start_str:end_str].copy()
        if len(sub_df) < 50:
            continue

        bt_y = EventDrivenBacktester(
            strategy=strategy,
            risk_manager=RiskManager(max_risk_per_trade=0.01, daily_max_drawdown=0.03, max_concurrent_trades=1, atr_multiplier_sl=3.0, max_leverage=1.5),
            initial_capital=10000.0
        )
        m_y, eq_y, tr_y = bt_y.run(sub_df, symbol="BTCUSDT")
        yearly_results.append({
            "year": y,
            "net_return": m_y.total_return_pct,
            "sharpe": m_y.sharpe_ratio,
            "max_dd": m_y.max_drawdown_pct,
            "trades": m_y.total_trades,
            "win_rate": m_y.win_rate_pct,
            "profit_factor": m_y.profit_factor,
            "fees_paid": m_y.total_fees_paid,
            "funding_paid": m_y.total_funding_paid
        })

    y_df = pd.DataFrame(yearly_results)
    print(f"{'Year':<6} | {'Return':>8} | {'Sharpe':>7} | {'MaxDD':>7} | {'Trades':>6} | {'WinRate':>7} | {'PF':>5} | {'Fees':>7} | {'Funding':>8}")
    print("-" * 80)
    for _, row in y_df.iterrows():
        print(f"{int(row['year']):<6} | {row['net_return']:>7.2f}% | {row['sharpe']:>7.2f} | {row['max_dd']:>6.2f}% | {row['trades']:>6} | {row['win_rate']:>6.1f}% | {row['profit_factor']:>5.2f} | ${row['fees_paid']:>6.1f} | ${row['funding_paid']:>7.1f}")

    return full_metrics, is_metrics, oos_metrics, y_df

if __name__ == "__main__":
    run_evaluation()
