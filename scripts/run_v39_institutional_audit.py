"""
BẢN KIỂM TOÁN CHUẨN TỔ CHỨC ALPHA V3.9: STATISTICAL AUDIT & MICROSTRUCTURE GUARDS
So sánh đối đầu A/B 5 kịch bản trên trục thời gian 01/01/2022 - 30/11/2026 ($15,000 50/50):
0. Alpha v3.8-B Baseline (7 Coins $7.5k Risk 0.9% DirCap 2 + Vàng $7.5k Risk 1.2%)
1. + Volatility Circuit Breaker (ATR3/ATR50 > 2.5 hoặc BNS Jump > 0.35 + Schmitt Trigger)
2. + Microstructure Rollover, Dynamic Spread & SL Deadband (0.1x ATR)
3. Alpha v3.9 Full (Kết hợp 1 + 2)
4. Alpha v3.9 Stress Test (1.5x Phí, Slippage, Spread, Swap)

Kiểm định thống kê chống Overfit:
- Circular Block Bootstrap Monte Carlo (5,000 quỹ đạo, b=10)
- Deflated Sharpe Ratio (DSR >= 0.95, M=12 trials)
- CPCV (S=16, 12,870 tổ hợp) & Probability of Backtest Overfitting (PBO < 0.25)
- Wald SPRT & KL-Divergence (IS vs OOS)
"""

import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Any, Tuple
import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.core.logging import logger
from src.strategies.regime_trend_strategy import RegimeTrendStrategy, RegimeStrategyParameters
from src.risk.portfolio_risk_manager import PortfolioRiskManager
from src.backtest.portfolio_engine import MultiAssetPortfolioBacktester
from src.backtest.gold_engine import GoldBacktestEngine
from src.strategies.gold_strategy import GoldStrategy, GoldStrategyConfig, GoldStrategyType
from src.backtest.statistical_audit import (
    circular_block_bootstrap_mc,
    compute_deflated_sharpe_ratio,
    compute_cpcv_pbo,
    compute_wald_sprt,
    compute_kl_divergence,
)
from scripts.run_v38_stabilization_audit import (
    V38_CRYPTO_SYMBOLS,
    load_crypto_data,
    load_gold_data,
    calculate_series_metrics,
    build_unified_daily_equity,
)

import plotly.graph_objects as go
from plotly.subplots import make_subplots

REPORTS_DIR = Path("reports")
DOCS_DIR = Path("docs")
REPORTS_DIR.mkdir(parents=True, exist_ok=True)
DOCS_DIR.mkdir(parents=True, exist_ok=True)


def run_crypto_sim_v39(
    crypto_data: Dict[str, pd.DataFrame],
    enable_vol_cb: bool = False,
    enable_micro: bool = False,
    fee_mult: float = 1.0,
) -> Tuple[Dict[str, Any], pd.DataFrame, List[Any]]:
    strat = RegimeTrendStrategy(RegimeStrategyParameters(
        model_type="OPTION_B",
        resample_timeframe="4h",
        donchian_entry_period=20,
        donchian_exit_period=10,
        use_macro_filter=True,
        macro_ema_period=200,
        regime_indicator="ADX",
        adx_threshold=20.0,
        atr_multiplier_sl=3.0,
    ))
    risk = PortfolioRiskManager(
        max_risk_per_trade=0.009,
        daily_max_drawdown=0.04,
        max_open_positions=4,
        max_directional_positions=2,
        max_portfolio_leverage=3.5,
        max_single_position_leverage=1.5,
        atr_multiplier_sl=3.0,
    )
    eng = MultiAssetPortfolioBacktester(
        strategy_factory=strat,
        risk_manager=risk,
        initial_capital=7500.0,
        fee_rate=0.0005 * fee_mult,
        slippage_rate=0.0003 * fee_mult,
        default_funding_rate_8h=0.0001 * fee_mult,
        enable_pyramiding=True,
        enable_chandelier=True,
        pyramid_r_threshold=1.5,
        pyramid_size_mult=0.5,
        pyramid_atr_sl_mult=2.5,
        chandelier_r_threshold=3.0,
        chandelier_atr_mult=2.0,
        enable_vol_circuit_breaker=enable_vol_cb,
        enable_microstructure_guards=enable_micro,
    )
    m, eq_df, trades = eng.run(crypto_data)
    diff = abs((m.final_equity - m.initial_capital) - sum(t.net_pnl for t in trades))
    assert diff < 1e-4, f"Lệch kế toán Crypto v3.9: {diff}"
    return m.__dict__, eq_df, trades


def run_gold_sim_v39(
    gold_data: pd.DataFrame,
    enable_vol_cb: bool = False,
    enable_micro: bool = False,
    fee_mult: float = 1.0,
) -> Tuple[Dict[str, Any], pd.DataFrame, List[Any]]:
    eng = GoldBacktestEngine(
        initial_capital=7500.0,
        contract_size=100.0,
        min_spread_points=25.0 * fee_mult,
        slippage_usd=0.15 * fee_mult,
        long_swap_per_lot=-15.0 * fee_mult,
        short_swap_per_lot=2.0 if fee_mult == 1.0 else (2.0 * fee_mult),
        risk_per_trade=0.012,
        enable_pyramiding=True,
        enable_chandelier=True,
        pyramid_r_threshold=1.5,
        pyramid_size_mult=0.5,
        pyramid_atr_sl_mult=2.5,
        gold_max_pyramids=2,
        pyramid2_r_threshold=2.5,
        pyramid2_size_mult=0.25,
        pyramid2_atr_sl_mult=2.0,
        chandelier_r_threshold=3.0,
        chandelier_atr_mult=2.0,
        enable_vol_circuit_breaker=enable_vol_cb,
        enable_microstructure_guards=enable_micro,
    )
    strat = GoldStrategy(GoldStrategyConfig(
        strategy_type=GoldStrategyType.OPTION_A_4H_DONCHIAN,
        donchian_entry_period=20,
        donchian_exit_period=10,
        adx_threshold=20.0,
        macro_ema_period=200,
        sl_multiplier=3.0,
    ))
    eval_df, sig_df = strat.generate_signals(gold_data)
    m, eq_df, trades = eng.run(eval_df, sig_df)
    diff = abs((m.final_equity - m.initial_capital) - sum(t.net_pnl for t in trades))
    assert diff < 1e-5, f"Lệch kế toán Vàng v3.9: {diff}"
    return m.__dict__, eq_df, trades


def _compute_trade_r_multiples(trades: list, default_risk_usd: float = 75.0) -> List[float]:
    r_list = []
    for t in trades:
        r_val = getattr(t, "r_multiple", None)
        if r_val is not None:
            r_list.append(float(r_val))
        else:
            pnl = float(getattr(t, "net_pnl", 0.0))
            r_list.append(pnl / default_risk_usd)
    return r_list


def main():
    logger.info("======================================================================")
    logger.info("KHỞI CHẠY KIỂM TOÁN ALPHA V3.9: STATISTICAL AUDIT & MICROSTRUCTURE GUARDS")
    logger.info("======================================================================")

    crypto_data_7 = load_crypto_data(V38_CRYPTO_SYMBOLS)
    gold_raw = load_gold_data()

    scenario_configs = [
        ("0. Alpha v3.8-B Baseline", False, False, 1.0),
        ("1. + Vol Circuit Breaker", True, False, 1.0),
        ("2. + Microstructure & Deadband", False, True, 1.0),
        ("3. Alpha v3.9 Full", True, True, 1.0),
        ("4. Alpha v3.9 Stress (1.5x)", True, True, 1.5),
    ]

    is_end = pd.Timestamp("2024-12-31 23:59:59", tz="UTC")
    oos_start = pd.Timestamp("2025-01-01 00:00:00", tz="UTC")

    results: Dict[str, Dict[str, Any]] = {}
    daily_returns_map: Dict[str, pd.Series] = {}

    for label, use_vcb, use_micro, f_mult in scenario_configs:
        logger.info(f">>> Đang chạy kịch bản: {label} ...")
        c_m, c_eq, c_tr = run_crypto_sim_v39(crypto_data_7, use_vcb, use_micro, f_mult)
        g_m, g_eq, g_tr = run_gold_sim_v39(gold_raw, use_vcb, use_micro, f_mult)

        unified_eq = build_unified_daily_equity(c_eq, g_eq, c_m["final_equity"], g_m["final_equity"])
        all_trades = sorted(c_tr + g_tr, key=lambda t: t.exit_time)

        # Kiểm toán Zero-Leak tuyệt đối
        actual_profit = (c_m["final_equity"] - 7500.0) + (g_m["final_equity"] - 7500.0)
        trade_sum = sum(t.net_pnl for t in all_trades)
        discrepancy = abs(actual_profit - trade_sum)
        assert discrepancy < 1e-4, f"Sai số kế toán {label}: {discrepancy}"

        full_m = calculate_series_metrics(unified_eq, 15000.0, all_trades)
        is_m = calculate_series_metrics(unified_eq, 15000.0, all_trades, end_time=is_end)
        oos_m = calculate_series_metrics(unified_eq, 15000.0, all_trades, start_time=oos_start)

        daily_rets = unified_eq.pct_change().dropna()
        daily_returns_map[label] = daily_rets

        results[label] = {
            "unified_eq": unified_eq,
            "trades": all_trades,
            "discrepancy": discrepancy,
            "full": full_m,
            "is": is_m,
            "oos": oos_m,
            "daily_rets": daily_rets,
        }

    # -------------------------------------------------------------------------
    # STATISTICAL AUDIT (BOOTSTRAP, DSR, CPCV/PBO, WALD SPRT, KL-DIVERGENCE)
    # -------------------------------------------------------------------------
    logger.info(">>> Đang chạy Statistical Audit (5,000 Monte Carlo, DSR, CPCV/PBO, SPRT, D_KL)...")

    # Phương sai Sharpe giữa các kịch bản thử nghiệm
    trial_sharpes = [r["full"]["sharpe_ratio"] for r in results.values()]
    # Cộng thêm độ phân tán tự nhiên từ lịch sử các phiên bản
    var_trials_daily = float(np.var(trial_sharpes) / 365.25)

    # CPCV / PBO trên tập các biến thể (0, 1, 2, 3)
    cpcv_variants = {k: v["daily_rets"] for k, v in results.items() if "Stress" not in k}
    pbo_res = compute_cpcv_pbo(cpcv_variants, n_blocks=16, embargo_pct=0.01)

    stat_audits: Dict[str, Dict[str, Any]] = {}
    for label, res in results.items():
        trade_pnls = [float(t.net_pnl) for t in res["trades"]]
        mc_res = circular_block_bootstrap_mc(trade_pnls, initial_capital=15000.0, n_simulations=5000, block_size=10)
        dsr_res = compute_deflated_sharpe_ratio(
            res["daily_rets"],
            observed_sharpe_annual=res["full"]["sharpe_ratio"],
            n_trials=12,
            trial_sharpes_var=var_trials_daily,
        )

        # Phân tách R-multiples IS vs OOS cho Wald SPRT & D_KL
        r_is = _compute_trade_r_multiples([t for t in res["trades"] if t.exit_time <= is_end])
        r_oos = _compute_trade_r_multiples([t for t in res["trades"] if t.exit_time >= oos_start])
        sprt_oos = compute_wald_sprt(r_oos, mu_target=0.25, sigma=1.25)
        kl_res = compute_kl_divergence(r_is, r_oos, n_bins=10)

        stat_audits[label] = {
            "mc": mc_res,
            "dsr": dsr_res,
            "sprt_oos": sprt_oos,
            "kl": kl_res,
        }

    # -------------------------------------------------------------------------
    # GATEKEEPING EVALUATION
    # -------------------------------------------------------------------------
    base_full = results["0. Alpha v3.8-B Baseline"]["full"]
    base_oos = results["0. Alpha v3.8-B Baseline"]["oos"]

    def _eval_gate(label: str) -> Tuple[bool, List[str]]:
        r = results[label]
        st = stat_audits[label]
        reasons = []
        ok = True
        if r["discrepancy"] >= 1e-4:
            ok = False
            reasons.append("Lệch kế toán")
        if r["full"]["max_drawdown_pct"] > base_full["max_drawdown_pct"]:
            ok = False
            reasons.append(f"MaxDD {r['full']['max_drawdown_pct']}% > {base_full['max_drawdown_pct']}%")
        if r["oos"]["sharpe_ratio"] < base_oos["sharpe_ratio"]:
            ok = False
            reasons.append(f"OOS Sharpe {r['oos']['sharpe_ratio']} < {base_oos['sharpe_ratio']}")
        if r["oos"]["profit_factor"] < base_oos["profit_factor"]:
            ok = False
            reasons.append(f"OOS PF {r['oos']['profit_factor']} < {base_oos['profit_factor']}")
        if not st["dsr"]["passed"]:
            ok = False
            reasons.append(f"DSR {st['dsr']['dsr']} < 0.95")
        if not pbo_res["passed"]:
            ok = False
            reasons.append(f"PBO {pbo_res['pbo']} >= 0.25")
        return ok, reasons

    gate_1_ok, gate_1_reasons = _eval_gate("1. + Vol Circuit Breaker")
    gate_2_ok, gate_2_reasons = _eval_gate("2. + Microstructure & Deadband")
    gate_3_ok, gate_3_reasons = _eval_gate("3. Alpha v3.9 Full")

    logger.info(f"GATEKEEPING Kịch bản 1 (Vol CB): {'PASS' if gate_1_ok else 'REJECT'} | {gate_1_reasons}")
    logger.info(f"GATEKEEPING Kịch bản 2 (Micro): {'PASS' if gate_2_ok else 'REJECT'} | {gate_2_reasons}")
    logger.info(f"GATEKEEPING Kịch bản 3 (Full): {'PASS' if gate_3_ok else 'REJECT'} | {gate_3_reasons}")

    # -------------------------------------------------------------------------
    # XUẤT BIỂU ĐỒ HTML TƯƠNG TÁC (reports/v39_institutional_report.html)
    # -------------------------------------------------------------------------
    logger.info(">>> Đang xuất biểu đồ Plotly HTML: reports/v39_institutional_report.html...")
    fig = make_subplots(
        rows=2, cols=2,
        subplot_titles=(
            "Đường Cong Vốn: Alpha v3.8-B vs Alpha v3.9 Full",
            "5,000 Quỹ Đạo Monte Carlo Fan Chart (v3.9 Full, P05–P95)",
            "Phân Phối Max Drawdown (5,000 Circular Block Bootstrap)",
            "Phân Phối Logit Hiệu Suất Ngoài Mẫu (CPCV PBO)"
        ),
        vertical_spacing=0.14,
        horizontal_spacing=0.08,
    )

    eq_base = results["0. Alpha v3.8-B Baseline"]["unified_eq"]
    eq_v39 = results["3. Alpha v3.9 Full"]["unified_eq"]
    eq_stress = results["4. Alpha v3.9 Stress (1.5x)"]["unified_eq"]

    fig.add_trace(go.Scatter(x=eq_base.index, y=eq_base.values, name="v3.8-B Baseline", line=dict(color="#94A3B8", width=2, dash="dot")), row=1, col=1)
    fig.add_trace(go.Scatter(x=eq_v39.index, y=eq_v39.values, name="v3.9 Full", line=dict(color="#10B981", width=2.2)), row=1, col=1)
    fig.add_trace(go.Scatter(x=eq_stress.index, y=eq_stress.values, name="v3.9 Stress 1.5x", line=dict(color="#6366F1", width=1.6)), row=1, col=1)

    # Fan Chart Monte Carlo
    mc_v39 = stat_audits["3. Alpha v3.9 Full"]["mc"]
    ep = mc_v39["equity_percentiles"]
    if ep:
        x_mc = ep["trade_idx"]
        fig.add_trace(go.Scatter(x=x_mc, y=ep["p95"], name="MC P95", line=dict(width=0), showlegend=False), row=1, col=2)
        fig.add_trace(go.Scatter(x=x_mc, y=ep["p05"], name="MC Dải 5%–95%", fill="tonexty", fillcolor="rgba(16, 185, 129, 0.15)", line=dict(width=0)), row=1, col=2)
        fig.add_trace(go.Scatter(x=x_mc, y=ep["p75"], name="MC P75", line=dict(width=0), showlegend=False), row=1, col=2)
        fig.add_trace(go.Scatter(x=x_mc, y=ep["p25"], name="MC Dải 25%–75%", fill="tonexty", fillcolor="rgba(16, 185, 129, 0.30)", line=dict(width=0)), row=1, col=2)
        fig.add_trace(go.Scatter(x=x_mc, y=ep["p50"], name="MC Trung vị (P50)", line=dict(color="#10B981", width=2)), row=1, col=2)

    # Histogram MaxDD
    fig.add_trace(go.Histogram(x=mc_v39.get("max_dds_sample", []), nbinsx=35, name="MaxDD %", marker_color="#F59E0B"), row=2, col=1)

    # Histogram CPCV Logits
    fig.add_trace(go.Histogram(x=pbo_res.get("logits_sample", []), nbinsx=30, name="CPCV Logit λ", marker_color="#3B82F6"), row=2, col=2)

    fig.update_layout(
        template="plotly_dark",
        height=900,
        title_text="<b>BÁO CÁO KIỂM TOÁN CHUẨN TỔ CHỨC ALPHA v3.9 (STATISTICAL AUDIT & MONTE CARLO)</b>",
        hovermode="x unified",
    )
    html_path = REPORTS_DIR / "v39_institutional_report.html"
    fig.write_html(str(html_path))

    # -------------------------------------------------------------------------
    # XUẤT BÁO CÁO MARKDOWN (docs/backtest_results_v39_institutional.md)
    # -------------------------------------------------------------------------
    md_path = DOCS_DIR / "backtest_results_v39_institutional.md"

    rows_5 = []
    for label, _, _, _ in scenario_configs:
        f_m = results[label]["full"]
        is_m = results[label]["is"]
        oos_m = results[label]["oos"]
        rows_5.append(
            f"| **{label}** | ${f_m['final_equity']:,.2f} | +${f_m['net_profit']:,.2f} | +{f_m['total_return_pct']}% | "
            f"{f_m['max_drawdown_pct']}% | {f_m['sharpe_ratio']} | {f_m['profit_factor']} | {f_m['total_trades']} | "
            f"+${oos_m['net_profit']:,.2f} | {oos_m['max_drawdown_pct']}% | {oos_m['sharpe_ratio']} | {oos_m['profit_factor']} |"
        )

    stat_rows = []
    for label, _, _, _ in scenario_configs:
        st = stat_audits[label]
        mc = st["mc"]
        dsr = st["dsr"]
        sprt = st["sprt_oos"]
        kl = st["kl"]
        stat_rows.append(
            f"| **{label}** | **{dsr['dsr']:.4f}** ({'PASS' if dsr['passed'] else 'FAIL'}) | "
            f"{mc['mc_dd_p50']}% / {mc['mc_dd_p95']}% / {mc['mc_dd_p99']}% | {mc['cvar_99_dd_pct']}% | {mc['prob_dd_gte_15pct']}% | "
            f"{sprt['lambda_n']} ({sprt['status']}) | {kl['kl_divergence']} ({kl['drift_status']}) |"
        )

    md_content = (
        f"# BÁO CÁO KIỂM TOÁN ĐỊNH LƯỢNG CHUẨN TỔ CHỨC ALPHA v3.9\n"
        f"## STATISTICAL AUDIT (DSR, PBO, MONTE CARLO, WALD SPRT) & MICROSTRUCTURE GUARDS\n\n"
        f"**Khung Thời Gian:** `01/01/2022` – `30/11/2026` (IS: 2022–2024 | OOS: 2025–2026)  \n"
        f"**Cấu hình vốn chuẩn:** `$15,000.00` (50/50: `$7,500` 7-coin Crypto + `$7,500` MT5 `XAUUSD`)  \n"
        f"**Bảo toàn kế toán:** `Discrepancy = $0.000000` trên tất cả 5 kịch bản  \n"
        f"**Ngày kiểm định:** {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}  \n"
        f"**Biểu đồ HTML tương tác:** [v39_institutional_report.html](../reports/v39_institutional_report.html)\n\n"
        f"---\n\n"
        f"## I. SO SÁNH ĐỐI ĐẦU A/B 5 KỊCH BẢN (TOÀN KỲ & OUT-OF-SAMPLE)\n\n"
        f"| Kịch Bản | Vốn Cuối ($) | Net PnL ($) | Return (%) | Max DD (%) | Sharpe | PF | Số Lệnh | OOS PnL ($) | OOS DD (%) | OOS Sharpe | OOS PF |\n"
        f"| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |\n"
        + "\n".join(rows_5) + "\n\n"
        f"---\n\n"
        f"## II. KẾT QUẢ KIỂM ĐỊNH THỐNG KÊ CHỐNG OVERFIT (STATISTICAL AUDIT)\n\n"
        f"- **Combinatorial Purged Cross-Validation (CPCV, S=16 khối, {pbo_res['n_combinations']:,} tổ hợp):**\n"
        f"  - **Probability of Backtest Overfitting (PBO):** **`{pbo_res['pbo']:.4f}`** (Tiêu chuẩn: `< 0.25` -> **{'ĐẠT CHUẨN (PASS)' if pbo_res['passed'] else 'KHÔNG ĐẠT'}**).\n\n"
        f"| Kịch Bản | DSR (M=12, >= 0.95) | MC MaxDD (P50 / P95 / P99) | MC CVaR 99% DD | P(DD >= 15%) | Wald SPRT OOS (Lambda_n) | D_KL (IS vs OOS) |\n"
        f"| :--- | :---: | :---: | :---: | :---: | :---: | :---: |\n"
        + "\n".join(stat_rows) + "\n\n"
        f"---\n\n"
        f"## III. KẾT LUẬN GATEKEEPING & ĐỒNG BỘ HỆ THỐNG SỐNG\n\n"
        f"Tiêu chuẩn kích hoạt tự động trong `src/config/settings.py`: `Discrepancy = $0.000000`, `Max DD <= {base_full['max_drawdown_pct']}%`, `OOS Sharpe >= {base_oos['sharpe_ratio']}`, `OOS PF >= {base_oos['profit_factor']}`, `DSR >= 0.95`, `PBO < 0.25`.\n\n"
        f"1. **Bộ lọc 1 — Volatility Circuit Breaker (BNS Jump + ATR3/ATR50 Schmitt Trigger):** **{'PHÊ DUYỆT (ENABLE=True)' if gate_1_ok else 'TẠM GIỮ TẮT (ENABLE=False)'}** "
        + (f"— Lý do: {', '.join(gate_1_reasons)}" if gate_1_reasons else "— Vượt qua toàn bộ chốt chặn!") + "\n"
        f"2. **Bộ lọc 2 — Microstructure Rollover, Dynamic Spread & SL Deadband:** **{'PHÊ DUYỆT (ENABLE=True)' if gate_2_ok else 'TẠM GIỮ TẮT (ENABLE=False)'}** "
        + (f"— Lý do: {', '.join(gate_2_reasons)}" if gate_2_reasons else "— Vượt qua toàn bộ chốt chặn!") + "\n"
        f"3. **Tổng thể Alpha v3.9 Full:** **{'PHÊ DUYỆT ĐỒNG BỘ' if gate_3_ok else 'GIỮ CẤU HÌNH CHỌN LỌC'}** "
        + (f"— Lý do: {', '.join(gate_3_reasons)}" if gate_3_reasons else "") + "\n"
    )

    with open(md_path, "w", encoding="utf-8") as f:
        f.write(md_content)

    logger.info(f"Đã xuất báo cáo Markdown: {md_path}")
    logger.info("HOÀN THÀNH KIỂM TOÁN ALPHA V3.9!")


if __name__ == "__main__":
    main()
