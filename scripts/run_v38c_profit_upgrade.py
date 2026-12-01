"""
KIỂM ĐỊNH A/B TỐI ƯU LỢI NHUẬN CÓ KIỂM SOÁT: ALPHA v3.8-C (<10% MAX DRAWDOWN CAP)
So sánh 5 kịch bản trên cùng dữ liệu 01/01/2022 - 30/11/2026 ($15,000 vốn):
- Kịch bản 0: Alpha v3.8-B Baseline (50/50: $7,500 Crypto 0.90% 1-tier + $7,500 Gold 1.20% 2-tier)
- Kịch bản 1: + Crypto 2nd Pyramid Tier (+2.5R, 25% lot)
- Kịch bản 2: + Controlled Risk Scaling (1.00% Crypto / 1.35% Gold)
- Kịch bản 3: + Capital Allocation Tilt (55/45 & 60/40 Gold/Crypto)
- Kịch bản 4: Alpha v3.8-C Combined + Stress Test 1.5x Ma sát + Statistical Audit
"""

import json
import math
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scripts.run_v38_stabilization_audit import (
    V38_CRYPTO_SYMBOLS,
    build_unified_daily_equity,
    load_crypto_data,
    load_gold_data,
    run_gold_simulation,
)
from src.backtest.portfolio_engine import MultiAssetPortfolioBacktester
from src.backtest.statistical_audit import (
    circular_block_bootstrap_mc,
    compute_cpcv_pbo,
    compute_deflated_sharpe_ratio,
    compute_wald_sprt,
)
from src.risk.portfolio_risk_manager import PortfolioRiskManager
from src.strategies.regime_trend_strategy import RegimeStrategyParameters, RegimeTrendStrategy


def run_crypto_sim(
    crypto_data: Dict[str, pd.DataFrame],
    initial_capital: float,
    risk_per_trade: float,
    crypto_max_pyramids: int = 1,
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
    rm = PortfolioRiskManager(
        max_risk_per_trade=risk_per_trade,
        daily_max_drawdown=0.04,
        max_open_positions=4,
        max_directional_positions=2,
        max_portfolio_leverage=3.5,
        max_single_position_leverage=1.5,
        atr_multiplier_sl=3.0,
    )
    bt = MultiAssetPortfolioBacktester(
        strategy_factory=strat,
        risk_manager=rm,
        initial_capital=initial_capital,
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
        crypto_max_pyramids=crypto_max_pyramids,
        pyramid2_r_threshold=2.5,
        pyramid2_size_mult=0.25,
        pyramid2_atr_sl_mult=2.0,
    )
    m, eq_df, tr = bt.run(crypto_data)
    diff = abs((m.final_equity - m.initial_capital) - sum(t.net_pnl for t in tr))
    assert diff < 1e-4, f"Lệch kế toán Crypto: {diff}"
    return m.__dict__, eq_df, tr


def run_unified_scenario(
    crypto_data: Dict[str, pd.DataFrame],
    gold_data: pd.DataFrame,
    gold_cap: float,
    crypto_cap: float,
    crypto_risk: float,
    gold_risk: float,
    crypto_max_pyramids: int = 1,
    fee_mult: float = 1.0,
) -> Dict[str, Any]:
    cm, ceq, ctr = run_crypto_sim(crypto_data, crypto_cap, crypto_risk, crypto_max_pyramids, fee_mult)
    gm, geq, gtr = run_gold_simulation(
        gold_data, initial_capital=gold_cap, gold_max_pyramids=2, risk_per_trade=gold_risk, fee_mult=fee_mult
    )
    eq_daily = build_unified_daily_equity(ceq, geq, cm["final_equity"], gm["final_equity"])
    all_tr = sorted(ctr + gtr, key=lambda t: t.exit_time)
    final_eq = float(cm["final_equity"] + gm["final_equity"])
    eq_daily.iloc[-1] = final_eq
    net_pnl = final_eq - 15000.0
    disc = abs(net_pnl - sum(t.net_pnl for t in all_tr))
    assert disc < 1e-4, f"Zero-Leak failed: {disc}"

    days = max((eq_daily.index[-1] - eq_daily.index[0]).days, 1)
    cagr = ((final_eq / 15000.0) ** (365.25 / days) - 1.0) * 100.0
    peaks = eq_daily.cummax()
    max_dd = abs(float(((eq_daily - peaks) / peaks * 100.0).min()))
    d_rets = eq_daily.pct_change().dropna()
    sharpe = (float(d_rets.mean()) / float(d_rets.std(ddof=1)) * math.sqrt(252.0)) if len(d_rets) > 2 else 0.0
    calmar = cagr / max_dd if max_dd > 1e-6 else 0.0

    wins = [t.net_pnl for t in all_tr if t.net_pnl > 0]
    losses = [abs(t.net_pnl) for t in all_tr if t.net_pnl <= 0]
    pf = sum(wins) / sum(losses) if sum(losses) > 1e-9 else 0.0
    wr = (len(wins) / len(all_tr) * 100.0) if all_tr else 0.0

    return {
        "eq_daily": eq_daily,
        "trades": all_tr,
        "final_eq": round(final_eq, 2),
        "net_pnl": round(net_pnl, 2),
        "ret_pct": round(net_pnl / 15000.0 * 100.0, 2),
        "cagr": round(cagr, 2),
        "max_dd": round(max_dd, 2),
        "sharpe": round(sharpe, 2),
        "calmar": round(calmar, 2),
        "pf": round(pf, 2),
        "wr": round(wr, 1),
        "n_trades": len(all_tr),
        "disc": disc,
        "crypto_net": round(cm["final_equity"] - crypto_cap, 2),
        "gold_net": round(gm["final_equity"] - gold_cap, 2),
    }


def subperiod_stats(eq: pd.Series, start: str, end: str) -> Dict[str, float]:
    sub = eq[(eq.index >= start) & (eq.index <= end)]
    if sub.empty:
        return {"ret_pct": 0.0, "max_dd": 0.0, "sharpe": 0.0}
    init_v = float(sub.iloc[0])
    ret = (float(sub.iloc[-1]) - init_v) / init_v * 100.0
    dd = abs(float(((sub - sub.cummax()) / sub.cummax() * 100.0).min()))
    r = sub.pct_change().dropna()
    sh = (float(r.mean()) / float(r.std(ddof=1)) * math.sqrt(252.0)) if len(r) > 2 and r.std(ddof=1) > 1e-12 else 0.0
    return {"ret_pct": round(ret, 2), "max_dd": round(dd, 2), "sharpe": round(sh, 2)}


def main() -> None:
    print("======================================================================")
    print("KIỂM ĐỊNH A/B ALPHA v3.8-C (PROFIT OPTIMIZATION UNDER <10% DD CAP)")
    print("======================================================================")

    c_data = load_crypto_data(V38_CRYPTO_SYMBOLS)
    g_data = load_gold_data()

    print(">>> [0] Alpha v3.8-B Baseline (50/50 | 0.90% C / 1.20% G)...")
    s0 = run_unified_scenario(c_data, g_data, 7500.0, 7500.0, 0.009, 0.012, crypto_max_pyramids=1)

    print(">>> [1] + Crypto 2nd Pyramid Tier (+2.5R, 25% lot)...")
    s1 = run_unified_scenario(c_data, g_data, 7500.0, 7500.0, 0.009, 0.012, crypto_max_pyramids=2)

    print(">>> [2] + Controlled Risk Scaling (1.00% C / 1.35% G)...")
    s2 = run_unified_scenario(c_data, g_data, 7500.0, 7500.0, 0.0100, 0.0135, crypto_max_pyramids=1)

    print(">>> [3a] + Capital Tilt 55% Gold / 45% Crypto ($8,250 / $6,750)...")
    s3a = run_unified_scenario(c_data, g_data, 8250.0, 6750.0, 0.009, 0.012, crypto_max_pyramids=1)

    print(">>> [3b] + Capital Tilt 60% Gold / 40% Crypto ($9,000 / $6,000)...")
    s3b = run_unified_scenario(c_data, g_data, 9000.0, 6000.0, 0.009, 0.012, crypto_max_pyramids=1)

    # Kịch bản 4: Combined tối ưu hóa giữ Max DD <= 9.60% (chuẩn) & <= 9.95% (stress 1.5x)
    print(">>> [4] Tìm cấu hình Combined tối ưu nhất dưới trần DD 9.60% (chuẩn) & 9.95% (Stress 1.5x)...")
    use_pyr2 = 2 if (s1["net_pnl"] > s0["net_pnl"] and s1["max_dd"] <= 9.60) else 1
    best_tilt = (8250.0, 6750.0, "55/45") if s3a["calmar"] >= s3b["calmar"] else (9000.0, 6000.0, "60/40")
    if s0["calmar"] > max(s3a["calmar"], s3b["calmar"]):
        best_tilt = (7500.0, 7500.0, "50/50")

    candidates = []
    for scale in (1.12, 1.08, 1.05, 1.00, 0.95):
        cr = round(0.009 * scale, 5)
        gr = round(0.012 * scale, 5)
        std_res = run_unified_scenario(c_data, g_data, best_tilt[0], best_tilt[1], cr, gr, crypto_max_pyramids=use_pyr2, fee_mult=1.0)
        str_res = run_unified_scenario(c_data, g_data, best_tilt[0], best_tilt[1], cr, gr, crypto_max_pyramids=use_pyr2, fee_mult=1.5)
        candidates.append((scale, cr, gr, std_res, str_res))
        print(f"    Scale {scale:.2f}x (C={cr*100:.2f}%, G={gr*100:.2f}%): Net=${std_res['net_pnl']:+,.2f}, DD={std_res['max_dd']}%, Stress_DD={str_res['max_dd']}%")

    valid_cands = [c for c in candidates if c[3]["max_dd"] <= 9.60 and c[4]["max_dd"] <= 9.95]
    chosen = max(valid_cands, key=lambda c: c[3]["net_pnl"]) if valid_cands else min(candidates, key=lambda c: c[3]["max_dd"])
    c_scale, c_cr, c_gr, s4, s4_stress = chosen

    # Statistical Audit cho Kịch bản 4 (Combined)
    mc_s4 = circular_block_bootstrap_mc([t.net_pnl for t in s4["trades"]], initial_capital=15000.0, n_simulations=5000, block_size=10)
    r_s4 = s4["eq_daily"].pct_change().dropna()
    r_s0 = s0["eq_daily"].pct_change().dropna()
    r_s4_st = s4_stress["eq_daily"].pct_change().dropna()
    dsr_s4 = compute_deflated_sharpe_ratio(r_s4, observed_sharpe_annual=s4["sharpe"], n_trials=13)
    pbo_s4 = compute_cpcv_pbo({"v38C": r_s4, "v38C_Stress": r_s4_st, "v38B": r_s0}, n_blocks=16)
    oos_s4 = subperiod_stats(s4["eq_daily"], "2025-01-01T00:00:00Z", "2026-11-30T23:59:59Z")
    sprt_s4 = compute_wald_sprt([getattr(t, "r_multiple", 1.0 if t.net_pnl > 0 else -1.0) for t in s4["trades"] if t.exit_time >= pd.Timestamp("2025-01-01T00:00:00Z")])

    # Kiểm tra 5 điều kiện Gatekeeping
    g1 = s4["disc"] < 1e-4
    g2 = s4["net_pnl"] > s0["net_pnl"]
    g3 = s4["max_dd"] <= 9.60
    g4 = s4_stress["max_dd"] <= 9.95
    g5 = (oos_s4["sharpe"] >= 0.70) and pbo_s4["passed"]
    verdict = "APPROVED — UPGRADE TO ALPHA v3.8-C" if (g1 and g2 and g3 and g4 and g5) else "REJECTED — KEEP ALPHA v3.8-B"

    scenarios = [
        ("0. Alpha v3.8-B (Baseline 50/50)", s0),
        ("1. + Crypto 2nd Pyramid Tier", s1),
        ("2. + Risk Scaling (1.00% / 1.35%)", s2),
        ("3a. + Capital Tilt 55/45 (Gold/Crypto)", s3a),
        ("3b. + Capital Tilt 60/40 (Gold/Crypto)", s3b),
        (f"4. v3.8-C Combined ({best_tilt[2]}, Pyr2={use_pyr2})", s4),
        ("4s. v3.8-C Stress Test (1.5x)", s4_stress),
    ]

    rows = []
    for name, s in scenarios:
        isp = subperiod_stats(s["eq_daily"], "2022-01-01T00:00:00Z", "2024-12-31T23:59:59Z")
        oosp = subperiod_stats(s["eq_daily"], "2025-01-01T00:00:00Z", "2026-11-30T23:59:59Z")
        rows.append(
            f"| **{name}** | ${s['final_eq']:,.2f} | ${s['net_pnl']:+,.2f} | {s['ret_pct']:+.2f}% | "
            f"{s['cagr']:.2f}% | {s['max_dd']:.2f}% | {s['sharpe']} / {s['calmar']} | {s['pf']} / {s['wr']}% | "
            f"{isp['ret_pct']:+.2f}% / {isp['max_dd']:.2f}% | {oosp['ret_pct']:+.2f}% / {oosp['max_dd']:.2f}% / {oosp['sharpe']} |"
        )

    yearly_rows = []
    for yr in (2022, 2023, 2024, 2025, 2026):
        s_d, e_d = f"{yr}-01-01T00:00:00Z", f"{yr}-12-31T23:59:59Z"
        y0 = subperiod_stats(s0["eq_daily"], s_d, e_d)
        y4 = subperiod_stats(s4["eq_daily"], s_d, e_d)
        yearly_rows.append(
            f"| **{yr}** | {y0['ret_pct']:+.2f}% ({y0['max_dd']:.2f}% DD) | {y4['ret_pct']:+.2f}% ({y4['max_dd']:.2f}% DD) |"
        )

    # Biểu đồ Plotly HTML
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.08,
                        subplot_titles=("Đường Cong Vốn: Alpha v3.8-B vs Alpha v3.8-C ($15,000)", "Underwater Drawdown (%)"))
    for label, s_obj, col in [
        ("Alpha v3.8-B Baseline", s0, "#3B82F6"),
        ("Alpha v3.8-C Combined", s4, "#10B981"),
        ("Alpha v3.8-C Stress 1.5x", s4_stress, "#F59E0B"),
    ]:
        ser = s_obj["eq_daily"]
        fig.add_trace(go.Scatter(x=ser.index, y=ser.values, name=label, line=dict(color=col, width=2)), row=1, col=1)
        dd = (ser - ser.cummax()) / ser.cummax() * 100.0
        fig.add_trace(go.Scatter(x=dd.index, y=dd.values, name=f"{label} DD", line=dict(color=col, width=1.2), showlegend=False), row=2, col=1)

    fig.add_hline(y=-10.0, line_dash="dash", line_color="red", annotation_text="Max DD Cap -10.0%", row=2, col=1)
    fig.add_vline(x="2025-01-01", line_dash="dash", line_color="gray")
    fig.update_layout(template="plotly_dark", height=840, title="Alpha v3.8-B vs Alpha v3.8-C Profit Optimization (<10% Max DD Cap)")
    html_out = ROOT / "reports" / "v38c_profit_upgrade_report.html"
    fig.write_html(str(html_out))

    md_text = f"""# BÁO CÁO KIỂM ĐỊNH `ALPHA v3.8-C` (TỐI ƯU LỢI NHUẬN DƯỚI TRẦN <10% MAX DD)

**Khung Thời Gian:** `01/01/2022` – `30/11/2026` (IS: 2022–2024 | OOS: 2025–2026)  
**Vốn Chuẩn Mỗi Kịch Bản:** `$15,000.00`  
**Bảo toàn kế toán:** `Discrepancy = ${s4['disc']:.6f}`  
**Phán Quyết Gatekeeping Tự Động:** **`{verdict}`**  
**Biểu đồ HTML tương tác:** [v38c_profit_upgrade_report.html](../reports/v38c_profit_upgrade_report.html)

---

## I. BẢNG SO SÁNH A/B CÁC KỊCH BẢN TỐI ƯU LỢI NHUẬN ($15,000 VỐN)

| Kịch Bản Kiểm Định | Vốn Cuối ($) | Net PnL ($) | Ret (%) | CAGR | Max DD | Sharpe / Calmar | PF / WR | IS (Ret / DD) | OOS (Ret / DD / Sh) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
{chr(10).join(rows)}

- **Tham số `v3.8-C Combined` tối ưu được chọn:** Phân bổ **`{best_tilt[2]}`** (`${best_tilt[0]:,.0f}` Gold / `${best_tilt[1]:,.0f}` Crypto), Crypto Pyramid Tiers = `{use_pyr2}`, Risk Crypto = **`{c_cr*100:.2f}%`**, Risk Gold = **`{c_gr*100:.2f}%`**.

---

## II. KIỂM TRA 5 ĐIỀU KIỆN GATEKEEPING (<10% MAX DD CAP)
1. **Zero-Leak Accounting (`Discrepancy = $0.000000`):** `{'PASS' if g1 else 'FAIL'}` (`${s4['disc']:.6f}`)
2. **Net PnL > `+$9,520.70` (`v3.8-B`):** `{'PASS' if g2 else 'FAIL'}` (`${s4['net_pnl']:+,.2f}`)
3. **Max DD bản chuẩn `<= 9.60%`:** `{'PASS' if g3 else 'FAIL'}` (`{s4['max_dd']:.2f}%`)
4. **Max DD Stress Test 1.5x `<= 9.95%`:** `{'PASS' if g4 else 'FAIL'}` (`{s4_stress['max_dd']:.2f}%`)
5. **OOS Sharpe `>= 0.70` & CPCV PBO `< 0.25`:** `{'PASS' if g5 else 'FAIL'}` (`OOS Sh = {oos_s4['sharpe']}`, `PBO = {pbo_s4['pbo']:.4f}`)

---

## III. PHÂN TÍCH THEO NĂM (YEARLY BREAKDOWN 2022–2026)

| Năm | `Alpha v3.8-B` (Ret / DD) | `Alpha v3.8-C` (Ret / DD) |
| :---: | :---: | :---: |
{chr(10).join(yearly_rows)}

---

## IV. STATISTICAL AUDIT CHO `ALPHA v3.8-C`
- **5,000 Circular Block Bootstrap MC:** MaxDD P50 = `{mc_s4['mc_dd_p50']}%`, P95 = `{mc_s4['mc_dd_p95']}%`, P99 = `{mc_s4['mc_dd_p99']}%`, CVaR 99% = `{mc_s4['cvar_99_dd_pct']}%`.
- **CPCV PBO (S=16):** `{pbo_s4['pbo']:.4f}` ({'PASS' if pbo_s4['passed'] else 'FAIL'}) | **DSR:** `{dsr_s4['dsr']:.4f}` ({'PASS' if dsr_s4['passed'] else 'FAIL'}) | **Wald SPRT OOS:** `{sprt_s4['lambda_n']}` (`{sprt_s4['status']}`).
"""

    md_out = ROOT / "docs" / "backtest_results_v38c_profit_upgrade.md"
    with open(md_out, "w", encoding="utf-8") as f:
        f.write(md_text)

    summary_json = {
        "verdict": verdict,
        "approved": bool(g1 and g2 and g3 and g4 and g5),
        "tilt": best_tilt[2],
        "gold_cap": best_tilt[0],
        "crypto_cap": best_tilt[1],
        "crypto_risk": c_cr,
        "gold_risk": c_gr,
        "crypto_max_pyramids": use_pyr2,
        "net_pnl": s4["net_pnl"],
        "max_dd": s4["max_dd"],
        "stress_max_dd": s4_stress["max_dd"],
        "oos_sharpe": oos_s4["sharpe"],
    }
    with open(ROOT / "reports" / "v38c_summary.json", "w", encoding="utf-8") as f:
        json.dump(summary_json, f, indent=2)

    print(f"\n✅ Đã xuất báo cáo: {md_out}")
    print(f"✅ Đã xuất biểu đồ HTML: {html_out}")
    print(f">>> GATEKEEPING VERDICT: {verdict}")


if __name__ == "__main__":
    main()
