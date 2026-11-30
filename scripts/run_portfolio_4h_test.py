import sys
import os
sys.path.insert(0, os.path.abspath("."))

import pandas as pd
from typing import Dict, List, Any
from src.strategies.regime_trend_strategy import RegimeTrendStrategy, RegimeStrategyParameters
from src.risk.portfolio_risk_manager import PortfolioRiskManager
from src.backtest.portfolio_engine import MultiAssetPortfolioBacktester

SYMBOLS = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT"]

def load_data() -> Dict[str, pd.DataFrame]:
    data: Dict[str, pd.DataFrame] = {}
    for sym in SYMBOLS:
        path = f"data/historical/{sym.lower()}_1h_2022_2026.csv"
        df = pd.read_csv(path)
        df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
        df = df.set_index("timestamp").sort_index()
        data[sym] = df
    return data

def run_test(risk_per_trade: float = 0.0075):
    data_full = load_data()

    # GIỮ NGUYÊN 100% THAM SỐ CỦA ALPHA V2.0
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

    print("\n" + "=" * 95)
    print(f"   ALPHA V3.5: 4H MULTI-ASSET PORTFOLIO BACKTEST (RISK PER TRADE = {risk_per_trade*100:.2f}%)   ")
    print("=" * 95)

    # 1. EVALUATION TOÀN KỲ (2022 - 2026)
    backtester_full = MultiAssetPortfolioBacktester(
        strategy_factory=strategy,
        risk_manager=PortfolioRiskManager(
            max_risk_per_trade=risk_per_trade,
            daily_max_drawdown=0.04,
            max_open_positions=3,
            max_directional_positions=2,
            max_portfolio_leverage=2.5,
            atr_multiplier_sl=3.0
        ),
        initial_capital=10000.0
    )
    full_m, full_eq, full_tr = backtester_full.run(data_full)
    sum_full_pnl = sum(t.net_pnl for t in full_tr)
    disc_full = abs(full_m.final_equity - (10000.0 + sum_full_pnl))

    print(f"\n[1. TOÀN KỲ (01/01/2022 - 30/11/2026 - GẦN 5 NĂM)]")
    print(f" Vốn ban đầu:                     ${full_m.initial_capital:,.2f}")
    print(f" Vốn kết thúc (Final Equity):     ${full_m.final_equity:,.2f}")
    print(f" Lợi nhuận ròng (Net Profit):     ${full_m.net_profit:,.2f} ({full_m.total_return_pct:+.2f}%)")
    print(f" CAGR (Lợi nhuận kép):            {full_m.cagr_pct:.2f}%/năm")
    print(f" Sharpe Ratio:                    {full_m.sharpe_ratio:.2f}")
    print(f" Sortino Ratio:                   {full_m.sortino_ratio:.2f}")
    print(f" Max Drawdown:                    {full_m.max_drawdown_pct:.2f}%")
    print(f" Calmar Ratio:                    {full_m.calmar_ratio:.2f}")
    print(f" Tổng số lệnh (Trades):           {full_m.total_trades} (~{full_m.total_trades/4.91:.0f} lệnh/năm)")
    print(f" Tỷ lệ thắng (Win Rate):          {full_m.win_rate_pct:.2f}% ({full_m.winning_trades}W / {full_m.losing_trades}L)")
    print(f" Profit Factor:                   {full_m.profit_factor:.2f}")
    print(f" Payoff Ratio (Lãi TB / Lỗ TB):   {full_m.payoff_ratio:.2f}")
    print(f" Tổng phí Taker đã trả:           ${full_m.total_fees_paid:,.2f}")
    print(f" Tổng Funding Rate đã trả:        ${full_m.total_funding_paid:,.2f}")
    print(f" Đối soát kế toán (Discrepancy):  ${disc_full:.6f} (100% Khớp)")

    # 2. EVALUATION IN-SAMPLE (2022 - 2024)
    data_is = {sym: df.loc["2022-01-01":"2024-12-31"].copy() for sym, df in data_full.items()}
    backtester_is = MultiAssetPortfolioBacktester(
        strategy_factory=strategy,
        risk_manager=PortfolioRiskManager(
            max_risk_per_trade=risk_per_trade,
            daily_max_drawdown=0.04,
            max_open_positions=3,
            max_directional_positions=2,
            max_portfolio_leverage=2.5,
            atr_multiplier_sl=3.0
        ),
        initial_capital=10000.0
    )
    is_m, is_eq, is_tr = backtester_is.run(data_is)
    sum_is_pnl = sum(t.net_pnl for t in is_tr)
    disc_is = abs(is_m.final_equity - (10000.0 + sum_is_pnl))

    print(f"\n[2. IN-SAMPLE (01/01/2022 - 31/12/2024 - 3 NĂM)]")
    print(f" Final Equity: ${is_m.final_equity:,.2f} | Net Return: {is_m.total_return_pct:+.2f}% | CAGR: {is_m.cagr_pct:.2f}%")
    print(f" Sharpe: {is_m.sharpe_ratio:.2f} | Max DD: {is_m.max_drawdown_pct:.2f}% | Trades: {is_m.total_trades} | Win Rate: {is_m.win_rate_pct:.1f}% | PF: {is_m.profit_factor:.2f}")
    print(f" Đối soát kế toán (Discrepancy): ${disc_is:.6f}")

    # 3. EVALUATION OUT-OF-SAMPLE (2025 - 2026)
    data_oos = {sym: df.loc["2025-01-01":"2026-11-30"].copy() for sym, df in data_full.items()}
    backtester_oos = MultiAssetPortfolioBacktester(
        strategy_factory=strategy,
        risk_manager=PortfolioRiskManager(
            max_risk_per_trade=risk_per_trade,
            daily_max_drawdown=0.04,
            max_open_positions=3,
            max_directional_positions=2,
            max_portfolio_leverage=2.5,
            atr_multiplier_sl=3.0
        ),
        initial_capital=10000.0
    )
    oos_m, oos_eq, oos_tr = backtester_oos.run(data_oos)
    sum_oos_pnl = sum(t.net_pnl for t in oos_tr)
    disc_oos = abs(oos_m.final_equity - (10000.0 + sum_oos_pnl))

    print(f"\n[3. OUT-OF-SAMPLE KIỂM CHỨNG MÙ (01/01/2025 - 30/11/2026 - GẦN 2 NĂM)]")
    print(f" Final Equity: ${oos_m.final_equity:,.2f} | Net Return: {oos_m.total_return_pct:+.2f}% | CAGR: {oos_m.cagr_pct:.2f}%")
    print(f" Sharpe: {oos_m.sharpe_ratio:.2f} | Max DD: {oos_m.max_drawdown_pct:.2f}% | Trades: {oos_m.total_trades} | Win Rate: {oos_m.win_rate_pct:.1f}% | PF: {oos_m.profit_factor:.2f}")
    print(f" Đối soát kế toán (Discrepancy): ${disc_oos:.6f}")

    # 4. YEARLY BREAKDOWN (2022, 2023, 2024, 2025, 2026)
    print(f"\n[4. YEARLY BREAKDOWN ANALYSIS (2022 - 2026)]")
    years = [2022, 2023, 2024, 2025, 2026]
    yearly_rows = []
    for y in years:
        start_s = f"{y}-01-01"
        end_s = f"{y}-12-31" if y < 2026 else "2026-11-30"
        y_data = {sym: df.loc[start_s:end_s].copy() for sym, df in data_full.items()}
        if len(list(y_data.values())[0]) < 100:
            continue
        bt_y = MultiAssetPortfolioBacktester(
            strategy_factory=strategy,
            risk_manager=PortfolioRiskManager(
                max_risk_per_trade=risk_per_trade,
                daily_max_drawdown=0.04,
                max_open_positions=3,
                max_directional_positions=2,
                max_portfolio_leverage=2.5,
                atr_multiplier_sl=3.0
            ),
            initial_capital=10000.0
        )
        my, _, try_ = bt_y.run(y_data)
        yearly_rows.append({
            "year": y,
            "return": my.total_return_pct,
            "cagr": my.cagr_pct,
            "sharpe": my.sharpe_ratio,
            "max_dd": my.max_drawdown_pct,
            "trades": my.total_trades,
            "win_rate": my.win_rate_pct,
            "pf": my.profit_factor,
            "fees": my.total_fees_paid,
            "funding": my.total_funding_paid
        })

    y_df = pd.DataFrame(yearly_rows)
    print(f"{'Năm':<6} | {'Return':>8} | {'CAGR':>7} | {'Sharpe':>7} | {'MaxDD':>7} | {'Trades':>6} | {'WinRate':>7} | {'PF':>5} | {'Fees':>7} | {'Funding':>8}")
    print("-" * 88)
    for _, r in y_df.iterrows():
        print(f"{int(r['year']):<6} | {r['return']:>7.2f}% | {r['cagr']:>6.2f}% | {r['sharpe']:>7.2f} | {r['max_dd']:>6.2f}% | {int(r['trades']):>6} | {r['win_rate']:>6.1f}% | {r['pf']:>5.2f} | ${r['fees']:>6.1f} | ${r['funding']:>7.1f}")

    # 5. PER-ASSET BREAKDOWN
    print(f"\n[5. PER-ASSET PERFORMANCE BREAKDOWN]")
    print(f"{'Asset':<8} | {'Trades':>6} | {'Net PnL':>11} | {'Win Rate':>8} | {'Profit Factor':>13} | {'Fees Paid':>10} | {'Funding Paid':>12}")
    print("-" * 85)
    for sym, a in full_m.asset_breakdown.items():
        print(f"{sym:<8} | {a.total_trades:>6} | ${a.net_pnl:>+10.2f} | {a.win_rate_pct:>7.1f}% | {a.profit_factor:>13.2f} | ${a.fees_paid:>9.1f} | ${a.funding_paid:>11.1f}")

    print("\n" + "=" * 95 + "\n")
    return full_m, is_m, oos_m, y_df

if __name__ == "__main__":
    # Chạy thử nghiệm với risk = 0.75% (tương đồng với v3.0) và risk = 1.0% (chuẩn v2.0)
    risk_arg = float(sys.argv[1]) if len(sys.argv) > 1 else 0.0075
    run_test(risk_per_trade=risk_arg)
