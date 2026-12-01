# BÁO CÁO KIỂM ĐỊNH `ALPHA v3.8-D` (GOLD 2-TIER PYRAMID + SINGLE-COIN SINGLE-ORDER CRYPTO)

**Khung Thời Gian:** `01/01/2022` – `30/11/2026` (IS: 2022–2024 | OOS: 2025–2026)  
**Vốn Chuẩn Mỗi Kịch Bản:** `$15,000.00`  
**Bảo toàn kế toán:** `Discrepancy = $0.000000`  
**Phán Quyết Gatekeeping Tự Động:** **`REJECTED — KEEP ALPHA v3.8-B`**  
**Biểu đồ HTML tương tác:** [v38d_gold_pyramid_single_crypto.html](../reports/v38d_gold_pyramid_single_crypto.html)

---

## I. BẢNG SO SÁNH A/B CÁC KỊCH BẢN ($15,000 VỐN)

| Kịch Bản | Vốn Cuối ($) | Net PnL ($) | Ret (%) | CAGR | Max DD | Sharpe / Calmar | PF / WR | Gold PnL (Lệnh) | Crypto PnL (Lệnh) | IS (Ret / DD) | OOS (Ret / DD / Sh) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **0. Alpha v3.8-B (50/50, 7-Coin)** | $24,520.70 | $+9,520.70 | +63.47% | 10.54% | 8.69% | 0.95 / 1.21 | 1.31 / 41.4% | $+3,237.35 (169) | $+6,283.35 (691) | +45.65% / 5.12% | +12.17% / 8.69% / 0.58 |
| **1. v3.8-D1 (50/50, BTC Single-Order)** | $21,343.07 | $+6,343.07 | +42.29% | 7.45% | 6.51% | 1.05 / 1.14 | 1.56 / 41.1% | $+3,237.35 (169) | $+3,105.71 (167) | +26.01% / 3.74% | +12.91% / 6.51% / 0.86 |
| **2. v3.8-D2 (50/50, SOL Single-Order)** | $19,314.10 | $+4,314.10 | +28.76% | 5.29% | 5.97% | 0.8 / 0.89 | 1.39 / 40.1% | $+3,237.35 (169) | $+1,076.75 (180) | +17.51% / 3.19% | +9.58% / 5.49% / 0.66 |
| **3. v3.8-D3 (60/40, BTCUSDT 1.15%, G 1.30%)** | $21,959.86 | $+6,959.86 | +46.40% | 8.08% | 6.25% | 1.04 / 1.29 | 1.57 / 41.1% | $+4,041.25 (169) | $+2,918.61 (167) | +28.34% / 4.52% | +14.07% / 6.25% / 0.92 |
| **3s. v3.8-D3 Stress Test (1.5x)** | $21,310.36 | $+6,310.36 | +42.07% | 7.42% | 6.58% | 0.96 / 1.13 | 1.51 / 40.5% | $+3,783.82 (169) | $+2,526.54 (167) | +25.35% / 4.84% | +13.34% / 6.58% / 0.87 |

---

## II. KIỂM TRA 4 ĐIỀU KIỆN GATEKEEPING
1. **Zero-Leak Accounting (`Discrepancy = $0.000000`):** `PASS` (`$0.000000`)
2. **Max DD bản chuẩn `<= 9.50%` & Stress Test 1.5x `<= 9.95%`:** `PASS` (`6.25%` / `6.58%`)
3. **OOS Sharpe `>= 0.65` & CPCV PBO `< 0.25`:** `FAIL` (`OOS Sh = 0.92`, `PBO = 0.6163`)
4. **Cải thiện Calmar (`> 1.21`) hoặc Sharpe (`> 0.95`) so với `v3.8-B`:** `PASS` (`Calmar 1.29 vs 1.21`, `Sharpe 1.04 vs 0.95`)

---

## III. PHÂN TÍCH THEO NĂM (YEARLY BREAKDOWN 2022–2026)

| Năm | `Alpha v3.8-B` (Ret / DD) | `Alpha v3.8-D3` (Ret / DD) |
| :---: | :---: | :---: |
| **2022** | +5.62% (4.14% DD) | +2.42% (4.13% DD) |
| **2023** | +13.03% (5.12% DD) | +13.28% (4.52% DD) |
| **2024** | +21.57% (4.68% DD) | +10.73% (3.60% DD) |
| **2025** | +1.70% (8.69% DD) | +5.20% (3.64% DD) |
| **2026** | +10.30% (8.09% DD) | +8.43% (6.25% DD) |

---

## IV. STATISTICAL AUDIT CHO `ALPHA v3.8-D3`
- **5,000 Circular Block Bootstrap MC:** MaxDD P50 = `6.66%`, P95 = `12.58%`, P99 = `16.53%`, CVaR 99% = `19.2%`.
- **CPCV PBO (S=16):** `0.6163` (FAIL) | **DSR:** `0.7236` (FAIL) | **Wald SPRT OOS:** `-7.0` (`STOP_DRIFT_ALERT`).
