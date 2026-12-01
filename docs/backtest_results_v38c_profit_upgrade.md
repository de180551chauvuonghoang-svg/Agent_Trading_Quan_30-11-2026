# BÁO CÁO KIỂM ĐỊNH `ALPHA v3.8-C` (TỐI ƯU LỢI NHUẬN DƯỚI TRẦN <10% MAX DD)

**Khung Thời Gian:** `01/01/2022` – `30/11/2026` (IS: 2022–2024 | OOS: 2025–2026)  
**Vốn Chuẩn Mỗi Kịch Bản:** `$15,000.00`  
**Bảo toàn kế toán:** `Discrepancy = $0.000000`  
**Phán Quyết Gatekeeping Tự Động:** **`REJECTED — KEEP ALPHA v3.8-B`**  
**Biểu đồ HTML tương tác:** [v38c_profit_upgrade_report.html](../reports/v38c_profit_upgrade_report.html)

---

## I. BẢNG SO SÁNH A/B CÁC KỊCH BẢN TỐI ƯU LỢI NHUẬN ($15,000 VỐN)

| Kịch Bản Kiểm Định | Vốn Cuối ($) | Net PnL ($) | Ret (%) | CAGR | Max DD | Sharpe / Calmar | PF / WR | IS (Ret / DD) | OOS (Ret / DD / Sh) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **0. Alpha v3.8-B (Baseline 50/50)** | $24,520.70 | $+9,520.70 | +63.47% | 10.54% | 8.69% | 0.95 / 1.21 | 1.31 / 41.4% | +45.65% / 5.12% | +12.17% / 8.69% / 0.58 |
| **1. + Crypto 2nd Pyramid Tier** | $24,520.70 | $+9,520.70 | +63.47% | 10.54% | 8.69% | 0.95 / 1.21 | 1.31 / 41.4% | +45.65% / 5.12% | +12.17% / 8.69% / 0.58 |
| **2. + Risk Scaling (1.00% / 1.35%)** | $25,275.13 | $+10,275.13 | +68.50% | 11.22% | 9.96% | 0.91 / 1.13 | 1.29 / 41.4% | +49.92% / 5.98% | +12.32% / 9.96% / 0.54 |
| **3a. + Capital Tilt 55/45 (Gold/Crypto)** | $23,861.71 | $+8,861.71 | +59.08% | 9.92% | 8.22% | 0.95 / 1.21 | 1.31 / 41.4% | +41.95% / 5.17% | +12.01% / 8.22% / 0.6 |
| **3b. + Capital Tilt 60/40 (Gold/Crypto)** | $23,694.09 | $+8,694.09 | +57.96% | 9.77% | 7.50% | 0.98 / 1.3 | 1.33 / 41.4% | +39.75% / 5.25% | +12.98% / 7.50% / 0.68 |
| **4. v3.8-C Combined (60/40, Pyr2=1)** | $24,681.96 | $+9,681.96 | +64.55% | 10.68% | 8.76% | 0.96 / 1.22 | 1.32 / 41.4% | +45.67% / 5.60% | +12.90% / 8.76% / 0.62 |
| **4s. v3.8-C Stress Test (1.5x)** | $23,435.91 | $+8,435.91 | +56.24% | 9.52% | 8.50% | 0.87 / 1.12 | 1.28 / 41.3% | +40.16% / 5.80% | +11.41% / 8.50% / 0.56 |

- **Tham số `v3.8-C Combined` tối ưu được chọn:** Phân bổ **`60/40`** (`$9,000` Gold / `$6,000` Crypto), Crypto Pyramid Tiers = `1`, Risk Crypto = **`1.01%`**, Risk Gold = **`1.34%`**.

---

## II. KIỂM TRA 5 ĐIỀU KIỆN GATEKEEPING (<10% MAX DD CAP)
1. **Zero-Leak Accounting (`Discrepancy = $0.000000`):** `PASS` (`$0.000000`)
2. **Net PnL > `+$9,520.70` (`v3.8-B`):** `PASS` (`$+9,681.96`)
3. **Max DD bản chuẩn `<= 9.60%`:** `PASS` (`8.76%`)
4. **Max DD Stress Test 1.5x `<= 9.95%`:** `PASS` (`8.50%`)
5. **OOS Sharpe `>= 0.70` & CPCV PBO `< 0.25`:** `FAIL` (`OOS Sh = 0.62`, `PBO = 0.7288`)

---

## III. PHÂN TÍCH THEO NĂM (YEARLY BREAKDOWN 2022–2026)

| Năm | `Alpha v3.8-B` (Ret / DD) | `Alpha v3.8-C` (Ret / DD) |
| :---: | :---: | :---: |
| **2022** | +5.62% (4.14% DD) | +3.76% (4.20% DD) |
| **2023** | +13.03% (5.12% DD) | +14.80% (5.60% DD) |
| **2024** | +21.57% (4.68% DD) | +21.90% (4.79% DD) |
| **2025** | +1.70% (8.69% DD) | +2.71% (8.76% DD) |
| **2026** | +10.30% (8.09% DD) | +9.92% (7.81% DD) |

---

## IV. STATISTICAL AUDIT CHO `ALPHA v3.8-C`
- **5,000 Circular Block Bootstrap MC:** MaxDD P50 = `11.52%`, P95 = `23.02%`, P99 = `30.4%`, CVaR 99% = `36.31%`.
- **CPCV PBO (S=16):** `0.7288` (FAIL) | **DSR:** `0.6676` (FAIL) | **Wald SPRT OOS:** `-18.16` (`STOP_DRIFT_ALERT`).
