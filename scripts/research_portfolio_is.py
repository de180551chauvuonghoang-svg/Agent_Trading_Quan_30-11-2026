import sys
import os
sys.path.insert(0, os.path.abspath("."))

import pandas as pd
from typing import Dict, List, Any
from src.strategies.intraday_breakout_strategy import IntradayBreakoutStrategy, IntradayStrategyParameters
from src.risk.portfolio_risk_manager import PortfolioRiskManager
from src.backtest.portfolio_engine import MultiAssetPortfolioBacktester

SYMBOLS = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT"]

def load_is_data() -> Dict[str, pd.DataFrame]:
    data: Dict[str, pd.DataFrame] = {}
    for sym in SYMBOLS:
        path = f"data/historical/{sym.lower()}_1h_2022_2026.csv"
        df = pd.read_csv(path)
        df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
        df = df.set_index("timestamp").sort_index()
        # Lọc tập In-Sample: 2022-01-01 đến 2024-12-31
        df_is = df.loc["2022-01-01":"2024-12-31"].copy()
        data[sym] = df_is
        print(f"Loaded IS for {sym}: {len(df_is)} bars ({df_is.index[0]} to {df_is.index[-1]})")
    return data

def run_is_research():
    data_is = load_is_data()
    results: List[Dict[str, Any]] = []

    configs = [
        # OPTION 1: 1H Donchian Breakout
        {
            "name": "Opt1: DC 24/12 | Macro 4H EMA200 | ADX>=20 | Risk 0.75%",
            "params": IntradayStrategyParameters(
                model_type="OPTION_1",
                use_macro_filter=True,
                macro_timeframe="4h",
                macro_ema_period=200,
                use_adx_filter=True,
                adx_threshold=20.0,
                donchian_entry_period=24,
                donchian_exit_period=12,
                atr_multiplier_sl=2.5
            ),
            "risk_pct": 0.0075
        },
        {
            "name": "Opt1: DC 24/12 | Macro 4H EMA200 | ADX>=20 | Risk 1.0%",
            "params": IntradayStrategyParameters(
                model_type="OPTION_1",
                use_macro_filter=True,
                macro_timeframe="4h",
                macro_ema_period=200,
                use_adx_filter=True,
                adx_threshold=20.0,
                donchian_entry_period=24,
                donchian_exit_period=12,
                atr_multiplier_sl=2.5
            ),
            "risk_pct": 0.01
        },
        {
            "name": "Opt1: DC 36/18 | Macro 4H EMA200 | ADX>=20 | Risk 1.0%",
            "params": IntradayStrategyParameters(
                model_type="OPTION_1",
                use_macro_filter=True,
                macro_timeframe="4h",
                macro_ema_period=200,
                use_adx_filter=True,
                adx_threshold=20.0,
                donchian_entry_period=36,
                donchian_exit_period=18,
                atr_multiplier_sl=2.5
            ),
            "risk_pct": 0.01
        },
        {
            "name": "Opt1: DC 48/24 | Macro 1D EMA200 | ADX>=22 | Risk 1.0%",
            "params": IntradayStrategyParameters(
                model_type="OPTION_1",
                use_macro_filter=True,
                macro_timeframe="1D",
                macro_ema_period=200,
                use_adx_filter=True,
                adx_threshold=22.0,
                donchian_entry_period=48,
                donchian_exit_period=24,
                atr_multiplier_sl=3.0
            ),
            "risk_pct": 0.01
        },
        {
            "name": "Opt1: DC 24/12 | Macro 1D EMA200 | ADX>=20 | Risk 1.0%",
            "params": IntradayStrategyParameters(
                model_type="OPTION_1",
                use_macro_filter=True,
                macro_timeframe="1D",
                macro_ema_period=200,
                use_adx_filter=True,
                adx_threshold=20.0,
                donchian_entry_period=24,
                donchian_exit_period=12,
                atr_multiplier_sl=2.5
            ),
            "risk_pct": 0.01
        },

        # OPTION 2: 1H Keltner Volatility Breakout + Volume Surge
        {
            "name": "Opt2: Keltner 20/1.5 | Vol>1.2x | Macro 4H | ADX>=20 | Risk 0.75%",
            "params": IntradayStrategyParameters(
                model_type="OPTION_2",
                use_macro_filter=True,
                macro_timeframe="4h",
                macro_ema_period=200,
                use_adx_filter=True,
                adx_threshold=20.0,
                keltner_ema_period=20,
                keltner_atr_multiplier=1.5,
                use_volume_filter=True,
                volume_multiplier=1.2,
                atr_multiplier_sl=2.5
            ),
            "risk_pct": 0.0075
        },
        {
            "name": "Opt2: Keltner 20/1.5 | Vol>1.2x | Macro 4H | ADX>=20 | Risk 1.0%",
            "params": IntradayStrategyParameters(
                model_type="OPTION_2",
                use_macro_filter=True,
                macro_timeframe="4h",
                macro_ema_period=200,
                use_adx_filter=True,
                adx_threshold=20.0,
                keltner_ema_period=20,
                keltner_atr_multiplier=1.5,
                use_volume_filter=True,
                volume_multiplier=1.2,
                atr_multiplier_sl=2.5
            ),
            "risk_pct": 0.01
        },
        {
            "name": "Opt2: Keltner 20/2.0 | Vol>1.2x | Macro 1D | ADX>=20 | Risk 1.0%",
            "params": IntradayStrategyParameters(
                model_type="OPTION_2",
                use_macro_filter=True,
                macro_timeframe="1D",
                macro_ema_period=200,
                use_adx_filter=True,
                adx_threshold=20.0,
                keltner_ema_period=20,
                keltner_atr_multiplier=2.0,
                use_volume_filter=True,
                volume_multiplier=1.2,
                atr_multiplier_sl=2.5
            ),
            "risk_pct": 0.01
        },
    ]

    for item in configs:
        strategy = IntradayBreakoutStrategy(item["params"])
        risk = PortfolioRiskManager(
            max_risk_per_trade=item["risk_pct"],
            daily_max_drawdown=0.03,
            max_open_positions=3,
            max_directional_positions=2,
            max_portfolio_leverage=2.5,
            atr_multiplier_sl=item["params"].atr_multiplier_sl
        )
        backtester = MultiAssetPortfolioBacktester(
            strategy_factory=strategy,
            risk_manager=risk,
            initial_capital=10000.0
        )
        metrics, eq_df, trades = backtester.run(data_is)

        results.append({
            "name": item["name"],
            "return": metrics.total_return_pct,
            "cagr": metrics.cagr_pct,
            "sharpe": metrics.sharpe_ratio,
            "max_dd": metrics.max_drawdown_pct,
            "trades": metrics.total_trades,
            "trades_per_year": metrics.total_trades / 3.0,
            "win_rate": metrics.win_rate_pct,
            "profit_factor": metrics.profit_factor,
            "fees": metrics.total_fees_paid,
            "funding": metrics.total_funding_paid,
            "params": item["params"],
            "risk_pct": item["risk_pct"]
        })

    res_df = pd.DataFrame(results).sort_values(by="sharpe", ascending=False)

    print("\n==========================================================================================================")
    print("                    MULTI-ASSET PORTFOLIO IN-SAMPLE RESULTS (2022-01-01 to 2024-12-31)                   ")
    print("==========================================================================================================")
    print(f"{'Config':<55} | {'Return':>7} | {'CAGR':>6} | {'Sharpe':>6} | {'MaxDD':>6} | {'Trades':>6} | {'Trd/Yr':>6} | {'WR':>5} | {'PF':>5}")
    print("-" * 120)
    for _, r in res_df.iterrows():
        print(f"{r['name']:<55} | {r['return']:>6.2f}% | {r['cagr']:>5.2f}% | {r['sharpe']:>6.2f} | {r['max_dd']:>5.2f}% | {r['trades']:>6} | {r['trades_per_year']:>6.0f} | {r['win_rate']:>4.1f}% | {r['profit_factor']:>5.2f}")

    best = res_df.iloc[0]
    print("\n==========================================================================================================")
    print(f"⭐ BEST PORTFOLIO IN-SAMPLE CONFIG: {best['name']}")
    print(f"   Return: +{best['return']:.2f}% | CAGR: {best['cagr']:.2f}% | Sharpe: {best['sharpe']:.2f} | Max DD: {best['max_dd']:.2f}% | Trades: {best['trades']} ({best['trades_per_year']:.0f}/năm)")
    print("==========================================================================================================")

    return res_df

if __name__ == "__main__":
    run_is_research()
