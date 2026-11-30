import sys
import os
sys.path.insert(0, os.path.abspath("."))

import pandas as pd
import numpy as np
from itertools import product
from typing import List, Dict, Any
from src.strategies.regime_trend_strategy import RegimeTrendStrategy, RegimeStrategyParameters
from src.risk.risk_manager import RiskManager
from src.backtest.engine import EventDrivenBacktester

def load_in_sample_data() -> pd.DataFrame:
    df = pd.read_csv("data/historical/btcusdt_1h_2022_2026.csv")
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    df = df.set_index("timestamp").sort_index()

    # STRICT IN-SAMPLE SPLIT: 2022-01-01 00:00:00 to 2024-12-31 23:59:59
    is_df = df.loc["2022-01-01":"2024-12-31"].copy()
    print(f"Loaded In-Sample (IS) data: {len(is_df)} 1H bars ({is_df.index[0]} to {is_df.index[-1]})")
    return is_df

def run_is_research():
    df_is = load_in_sample_data()
    results: List[Dict[str, Any]] = []

    # 1. Option A (EMA Trend + Macro + Regime)
    print("\n--- Exploring Option A: EMA Trend + Regime ---")
    opt_a_configs = [
        # (ema_fast, ema_slow, use_macro, regime, thresh, sl_mult, risk_pct)
        (20, 50, True, "ADX", 22.0, 3.0, 0.01),
        (21, 55, True, "ADX", 20.0, 3.0, 0.01),
        (21, 55, True, "ADX", 22.0, 3.0, 0.01),
        (21, 55, True, "CHOP", 55.0, 3.0, 0.01),
        (21, 55, False, "ADX", 22.0, 3.0, 0.01),
        (30, 75, True, "ADX", 22.0, 3.0, 0.01),
        (30, 75, True, "NONE", 0.0, 3.0, 0.01),
        (21, 55, True, "ADX", 22.0, 2.5, 0.0075),
        (30, 75, True, "ADX", 22.0, 3.0, 0.0075),
    ]

    for cfg in opt_a_configs:
        fast, slow, macro, reg, thresh, sl_m, r_pct = cfg
        params = RegimeStrategyParameters(
            model_type="OPTION_A",
            resample_timeframe="4h",
            ema_fast=fast,
            ema_slow=slow,
            use_macro_filter=macro,
            regime_indicator=reg,
            adx_threshold=thresh,
            chop_threshold=thresh,
            atr_multiplier_sl=sl_m
        )
        strategy = RegimeTrendStrategy(params)
        risk = RiskManager(max_risk_per_trade=r_pct, max_leverage=1.5, atr_multiplier_sl=sl_m)
        backtester = EventDrivenBacktester(strategy=strategy, risk_manager=risk, initial_capital=10000.0)
        metrics, _, _ = backtester.run(df_is, symbol="BTCUSDT")

        results.append({
            "model": "Option A (EMA)",
            "config": f"EMA {fast}/{slow} | Macro={macro} | {reg}>={thresh} | SL={sl_m}x | Risk={r_pct*100}%",
            "net_return": metrics.total_return_pct,
            "sharpe": metrics.sharpe_ratio,
            "max_dd": metrics.max_drawdown_pct,
            "trades": metrics.total_trades,
            "win_rate": metrics.win_rate_pct,
            "profit_factor": metrics.profit_factor,
            "params": params,
            "risk_pct": r_pct,
            "sl_mult": sl_m
        })

    # 2. Option B (Donchian Channel Breakout + Macro + Regime)
    print("\n--- Exploring Option B: Donchian Channel Breakout + Macro ---")
    opt_b_configs = [
        # (entry_win, exit_win, use_macro, regime, thresh, sl_mult, risk_pct)
        (20, 10, True, "ADX", 20.0, 3.0, 0.01),
        (20, 10, True, "ADX", 22.0, 3.0, 0.01),
        (20, 10, True, "CHOP", 55.0, 3.0, 0.01),
        (20, 10, True, "NONE", 0.0, 3.0, 0.01),
        (20, 10, False, "ADX", 22.0, 3.0, 0.01),
        (30, 15, True, "ADX", 22.0, 3.0, 0.01),
        (40, 20, True, "ADX", 22.0, 3.0, 0.01),
        (40, 20, True, "NONE", 0.0, 3.0, 0.01),
        (20, 10, True, "ADX", 22.0, 2.5, 0.0075),
        (20, 10, True, "ADX", 22.0, 3.0, 0.0075),
        (40, 20, True, "ADX", 22.0, 3.0, 0.0075),
    ]

    for cfg in opt_b_configs:
        entry_w, exit_w, macro, reg, thresh, sl_m, r_pct = cfg
        params = RegimeStrategyParameters(
            model_type="OPTION_B",
            resample_timeframe="4h",
            donchian_entry_period=entry_w,
            donchian_exit_period=exit_w,
            use_macro_filter=macro,
            regime_indicator=reg,
            adx_threshold=thresh,
            chop_threshold=thresh,
            atr_multiplier_sl=sl_m
        )
        strategy = RegimeTrendStrategy(params)
        risk = RiskManager(max_risk_per_trade=r_pct, max_leverage=1.5, atr_multiplier_sl=sl_m)
        backtester = EventDrivenBacktester(strategy=strategy, risk_manager=risk, initial_capital=10000.0)
        metrics, _, _ = backtester.run(df_is, symbol="BTCUSDT")

        results.append({
            "model": "Option B (Donchian)",
            "config": f"DC {entry_w}/{exit_w} | Macro={macro} | {reg}>={thresh} | SL={sl_m}x | Risk={r_pct*100}%",
            "net_return": metrics.total_return_pct,
            "sharpe": metrics.sharpe_ratio,
            "max_dd": metrics.max_drawdown_pct,
            "trades": metrics.total_trades,
            "win_rate": metrics.win_rate_pct,
            "profit_factor": metrics.profit_factor,
            "params": params,
            "risk_pct": r_pct,
            "sl_mult": sl_m
        })

    res_df = pd.DataFrame(results).sort_values(by="sharpe", ascending=False)

    print("\n==========================================================================================")
    print("                    IN-SAMPLE RESEARCH RESULTS (2022-01-01 to 2024-12-31)                 ")
    print("==========================================================================================")
    print(f"{'Model':<20} | {'Return':>8} | {'Sharpe':>7} | {'MaxDD':>7} | {'Trades':>6} | {'WinRate':>7} | {'PF':>5} | Config")
    print("-" * 110)
    for _, row in res_df.iterrows():
        print(f"{row['model']:<20} | {row['net_return']:>7.2f}% | {row['sharpe']:>7.2f} | {row['max_dd']:>6.2f}% | {row['trades']:>6} | {row['win_rate']:>6.1f}% | {row['profit_factor']:>5.2f} | {row['config']}")

    best = res_df.iloc[0]
    print("\n==========================================================================================")
    print(f"⭐ BEST IN-SAMPLE MODEL SELECTED: {best['model']} - {best['config']}")
    print(f"   Net Return: +{best['net_return']:.2f}% | Sharpe: {best['sharpe']:.2f} | Max DD: {best['max_dd']:.2f}% | Profit Factor: {best['profit_factor']:.2f}")
    print("==========================================================================================")

    return res_df

if __name__ == "__main__":
    run_is_research()
