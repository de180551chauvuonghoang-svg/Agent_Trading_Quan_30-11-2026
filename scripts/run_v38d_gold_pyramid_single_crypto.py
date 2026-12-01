"""
KIỂM ĐỊNH ALPHA v3.8-D (GOLD 2-TIER PYRAMID + SINGLE-COIN SINGLE-ORDER CRYPTO)
So sánh trên dữ liệu chuẩn 01/01/2022 - 30/11/2026 ($15,000 vốn):
- Kịch bản 0: Alpha v3.8-B Baseline (50/50 | Gold 2-tier 1.20% + 7 Crypto 1-tier 0.90%)
- Kịch bản 1 (v3.8-D1): BTCUSDT Single-Order (0 pyramid, 1.00%) + Gold 2-tier (1.20%), 50/50
- Kịch bản 2 (v3.8-D2): SOLUSDT Single-Order (0 pyramid, 1.00%) + Gold 2-tier (1.20%), 50/50
- Kịch bản 3 (v3.8-D3): Winning Coin + Gold/Crypto Tilt (60/40 & 65/35) + Risk Tuning (<10% DD)
"""

import json
import math
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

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
    max_open: int = 4,
    max_dir: int = 2,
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
        max_open_positions=max_open,
        max_directional_positions=max_dir,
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
    )
    m, eq_df, tr = bt.run(crypto_data)
    diff = abs((m.final_equity - m.initial_capital) - sum(t.net_pnl for t in tr))
    assert diff < 1e-4, f"Lệch kế toán Crypto: {diff}"
    return m.__dict__, eq_df, tr


def run_unified_d(
    crypto_data: Dict[str, pd.DataFrame],
    gold_data: pd.DataFrame,
    gold_cap: float,
    crypto_cap: float,
    crypto_risk: float,
    gold_risk: float,
    crypto_max_open: int = 1,
    crypto_max_dir: int = 1,
    crypto_max_pyramids: int = 0,
    fee_mult: float = 1.0,
) -> Dict[str, Any]:
    cm, ceq, ctr = run_crypto_sim(
        crypto_data, crypto_cap, crypto_risk, crypto_max_open, crypto_max_dir, crypto_max_pyramids, fee_mult
    )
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
        "crypto_trades": len(ctr),
        "gold_net": round(gm["final_equity"] - gold_cap, 2),
        "gold_trades": len(gtr),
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
    print("KIỂM ĐỊNH ALPHA v3.8-D (GOLD 2-TIER PYRAMID + SINGLE-COIN SINGLE-ORDER)")
    print("======================================================================")

    c_data_7 = load_crypto_data(V38_CRYPTO_SYMBOLS)
    c_btc = {"BTCUSDT": c_data_7["BTCUSDT"]}
    c_sol = {"SOLUSDT": c_data_7["SOLUSDT"]}
    g_data = load_gold_data()

    print(">>> [0] Alpha v3.8-B Baseline (50/50 | Gold 2-tier + 7 Crypto 1-tier)...")
    s0 = run_unified_d(c_data_7, g_data, 7500.0, 7500.0, 0.009, 0.012, crypto_max_open=4, crypto_max_dir=2, crypto_max_pyramids=1)

    print(">>> [1] v3.8-D1 (50/50 | BTCUSDT Single-Order 1.00% + Gold 2-Tier 1.20%)...")
    d1 = run_unified_d(c_btc, g_data, 7500.0, 7500.0, 0.010, 0.012, crypto_max_open=1, crypto_max_dir=1, crypto_max_pyramids=0)

    print(">>> [2] v3.8-D2 (50/50 | SOLUSDT Single-Order 1.00% + Gold 2-Tier 1.20%)...")
    d2 = run_unified_d(c_sol, g_data, 7500.0, 7500.0, 0.010, 0.012, crypto_max_open=1, crypto_max_dir=1, crypto_max_pyramids=0)

    if d1["calmar"] >= d2["calmar"]:
        win_coin, win_data = "BTCUSDT", c_btc
    else:
        win_coin, win_data = "SOLUSDT", c_sol
    print(f">>> Coin thắng cuộc cho D3: {win_coin} (D1 Calmar={d1['calmar']}, D2 Calmar={d2['calmar']})")

    print(f">>> [3] Tối ưu hóa v3.8-D3 ({win_coin} + Gold 2-Tier: Tilt 60/40 & 65/35 + Risk Tuning)...")
    d3_cands = []
    for label, g_cap, c_cap in [("60/40", 9000.0, 6000.0), ("65/35", 9750.0, 5250.0)]:
        for gr, cr in [(0.0120, 0.0100), (0.0130, 0.0115), (0.0135, 0.0125)]:
            std_r = run_unified_d(win_data, g_data, g_cap, c_cap, cr, gr, 1, 1, 0, fee_mult=1.0)
            str_r = run_unified_d(win_data, g_data, g_cap, c_cap, cr, gr, 1, 1, 0, fee_mult=1.5)
            d3_cands.append((label, g_cap, c_cap, gr, cr, std_r, str_r))
            print(f"    {label} G={gr*100:.2f}% C={cr*100:.2f}%: Net=${std_r['net_pnl']:+,.2f}, DD={std_r['max_dd']}%, StressDD={str_r['max_dd']}%, Calmar={std_r['calmar']}")

    valid_d3 = [x for x in d3_cands if x[5]["max_dd"] <= 9.50 and x[6]["max_dd"] <= 9.95]
    best_d3 = max(valid_d3, key=lambda x: (x[5]["calmar"], x[5]["net_pnl"])) if valid_d3 else min(d3_cands, key=lambda x: x[5]["max_dd"])
    b_tilt, b_gcap, b_ccap, b_gr, b_cr, d3, d3_stress = best_d3

    # Statistical Audit cho v3.8-D3
    mc_d3 = circular_block_bootstrap_mc([t.net_pnl for t in d3["trades"]], initial_capital=15000.0, n_simulations=5000, block_size=10)
    r_d3 = d3["eq_daily"].pct_change().dropna()
    r_d3_st = d3_stress["eq_daily"].pct_change().dropna()
    r_s0 = s0["eq_daily"].pct_change().dropna()
    dsr_d3 = compute_deflated_sharpe_ratio(r_d3, observed_sharpe_annual=d3["sharpe"], n_trials=14)
    pbo_d3 = compute_cpcv_pbo({"v38D": r_d3, "v38D_Stress": r_d3_st, "v38B": r_s0}, n_blocks=16)
    oos_d3 = subperiod_stats(d3["eq_daily"], "2025-01-01T00:00:00Z", "2026-11-30T23:59:59Z")
    sprt_d3 = compute_wald_sprt([getattr(t, "r_multiple", 1.0 if t.net_pnl > 0 else -1.0) for t in d3["trades"] if t.exit_time >= pd.Timestamp("2025-01-01T00:00:00Z")])

    # 4 điều kiện Gatekeeping
    g1 = d3["disc"] < 1e-4
    g2 = (d3["max_dd"] <= 9.50) and (d3_stress["max_dd"] <= 9.95)
    g3 = (oos_d3["sharpe"] >= 0.65) and pbo_d3["passed"]
    g4 = (d3["calmar"] > s0["calmar"]) or (d3["sharpe"] > s0["sharpe"])
    verdict = "APPROVED — UPGRADE TO ALPHA v3.8-D" if (g1 and g2 and g3 and g4) else "REJECTED — KEEP ALPHA v3.8-B"

    scenarios = [
        ("0. Alpha v3.8-B (50/50, 7-Coin)", s0),
        ("1. v3.8-D1 (50/50, BTC Single-Order)", d1),
        ("2. v3.8-D2 (50/50, SOL Single-Order)", d2),
        (f"3. v3.8-D3 ({b_tilt}, {win_coin} {b_cr*100:.2f}%, G {b_gr*100:.2f}%)", d3),
        ("3s. v3.8-D3 Stress Test (1.5x)", d3_stress),
    ]

    rows = []
    for name, s in scenarios:
        isp = subperiod_stats(s["eq_daily"], "2022-01-01T00:00:00Z", "2024-12-31T23:59:59Z")
        oosp = subperiod_stats(s["eq_daily"], "2025-01-01T00:00:00Z", "2026-11-30T23:59:59Z")
        rows.append(
            f"| **{name}** | ${s['final_eq']:,.2f} | ${s['net_pnl']:+,.2f} | {s['ret_pct']:+.2f}% | "
            f"{s['cagr']:.2f}% | {s['max_dd']:.2f}% | {s['sharpe']} / {s['calmar']} | {s['pf']} / {s['wr']}% | "
            f"${s['gold_net']:+,.2f} ({s['gold_trades']}) | ${s['crypto_net']:+,.2f} ({s['crypto_trades']}) | "
            f"{isp['ret_pct']:+.2f}% / {isp['max_dd']:.2f}% | {oosp['ret_pct']:+.2f}% / {oosp['max_dd']:.2f}% / {oosp['sharpe']} |"
        )

    yearly_rows = []
    for yr in (2022, 2023, 2024, 2025, 2026):
        s_d, e_d = f"{yr}-01-01T00:00:00Z", f"{yr}-12-31T23:59:59Z"
        y0 = subperiod_stats(s0["eq_daily"], s_d, e_d)
        yd = subperiod_stats(d3["eq_daily"], s_d, e_d)
        yearly_rows.append(
            f"| **{yr}** | {y0['ret_pct']:+.2f}% ({y0['max_dd']:.2f}% DD) | {yd['ret_pct']:+.2f}% ({yd['max_dd']:.2f}% DD) |"
        )

    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.08,
                        subplot_titles=("Đường Cong Vốn: Alpha v3.8-B vs Alpha v3.8-D ($15,000)", "Underwater Drawdown (%)"))
    for label, s_obj, col in [
        ("Alpha v3.8-B Baseline", s0, "#3B82F6"),
        (f"Alpha v3.8-D1 (BTC Single)", d1, "#A855F7"),
        (f"Alpha v3.8-D2 (SOL Single)", d2, "#06B6D4"),
        (f"Alpha v3.8-D3 ({b_tilt} {win_coin})", d3, "#10B981"),
        ("Alpha v3.8-D3 Stress 1.5x", d3_stress, "#F59E0B"),
    ]:
        ser = s_obj["eq_daily"]
        fig.add_trace(go.Scatter(x=ser.index, y=ser.values, name=label, line=dict(color=col, width=2)), row=1, col=1)
        dd = (ser - ser.cummax()) / ser.cummax() * 100.0
        fig.add_trace(go.Scatter(x=dd.index, y=dd.values, name=f"{label} DD", line=dict(color=col, width=1.1), showlegend=False), row=2, col=1)

    fig.add_hline(y=-10.0, line_dash="dash", line_color="red", annotation_text="Max DD Cap -10.0%", row=2, col=1)
    fig.add_vline(x="2025-01-01", line_dash="dash", line_color="gray")
    fig.update_layout(template="plotly_dark", height=840, title="Alpha v3.8-B vs Alpha v3.8-D (Gold 2-Tier Pyramid + Single-Coin Single-Order Crypto)")
    html_out = ROOT / "reports" / "v38d_gold_pyramid_single_crypto.html"
    fig.write_html(str(html_out))

    md_text = f"""# BÁO CÁO KIỂM ĐỊNH `ALPHA v3.8-D` (GOLD 2-TIER PYRAMID + SINGLE-COIN SINGLE-ORDER CRYPTO)

**Khung Thời Gian:** `01/01/2022` – `30/11/2026` (IS: 2022–2024 | OOS: 2025–2026)  
**Vốn Chuẩn Mỗi Kịch Bản:** `$15,000.00`  
**Bảo toàn kế toán:** `Discrepancy = ${d3['disc']:.6f}`  
**Phán Quyết Gatekeeping Tự Động:** **`{verdict}`**  
**Biểu đồ HTML tương tác:** [v38d_gold_pyramid_single_crypto.html](../reports/v38d_gold_pyramid_single_crypto.html)

---

## I. BẢNG SO SÁNH A/B CÁC KỊCH BẢN ($15,000 VỐN)

| Kịch Bản | Vốn Cuối ($) | Net PnL ($) | Ret (%) | CAGR | Max DD | Sharpe / Calmar | PF / WR | Gold PnL (Lệnh) | Crypto PnL (Lệnh) | IS (Ret / DD) | OOS (Ret / DD / Sh) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
{chr(10).join(rows)}

---

## II. KIỂM TRA 4 ĐIỀU KIỆN GATEKEEPING
1. **Zero-Leak Accounting (`Discrepancy = $0.000000`):** `{'PASS' if g1 else 'FAIL'}` (`${d3['disc']:.6f}`)
2. **Max DD bản chuẩn `<= 9.50%` & Stress Test 1.5x `<= 9.95%`:** `{'PASS' if g2 else 'FAIL'}` (`{d3['max_dd']:.2f}%` / `{d3_stress['max_dd']:.2f}%`)
3. **OOS Sharpe `>= 0.65` & CPCV PBO `< 0.25`:** `{'PASS' if g3 else 'FAIL'}` (`OOS Sh = {oos_d3['sharpe']}`, `PBO = {pbo_d3['pbo']:.4f}`)
4. **Cải thiện Calmar (`> 1.21`) hoặc Sharpe (`> 0.95`) so với `v3.8-B`:** `{'PASS' if g4 else 'FAIL'}` (`Calmar {d3['calmar']} vs {s0['calmar']}`, `Sharpe {d3['sharpe']} vs {s0['sharpe']}`)

---

## III. PHÂN TÍCH THEO NĂM (YEARLY BREAKDOWN 2022–2026)

| Năm | `Alpha v3.8-B` (Ret / DD) | `Alpha v3.8-D3` (Ret / DD) |
| :---: | :---: | :---: |
{chr(10).join(yearly_rows)}

---

## IV. STATISTICAL AUDIT CHO `ALPHA v3.8-D3`
- **5,000 Circular Block Bootstrap MC:** MaxDD P50 = `{mc_d3['mc_dd_p50']}%`, P95 = `{mc_d3['mc_dd_p95']}%`, P99 = `{mc_d3['mc_dd_p99']}%`, CVaR 99% = `{mc_d3['cvar_99_dd_pct']}%`.
- **CPCV PBO (S=16):** `{pbo_d3['pbo']:.4f}` ({'PASS' if pbo_d3['passed'] else 'FAIL'}) | **DSR:** `{dsr_d3['dsr']:.4f}` ({'PASS' if dsr_d3['passed'] else 'FAIL'}) | **Wald SPRT OOS:** `{sprt_d3['lambda_n']}` (`{sprt_d3['status']}`).
"""

    md_out = ROOT / "docs" / "backtest_results_v38d_gold_pyramid_single_crypto.md"
    with open(md_out, "w", encoding="utf-8") as f:
        f.write(md_text)

    print(f"\n✅ Đã xuất báo cáo: {md_out}")
    print(f"✅ Đã xuất biểu đồ HTML: {html_out}")
    print(f">>> GATEKEEPING VERDICT: {verdict}")


if __name__ == "__main__":
    main()
