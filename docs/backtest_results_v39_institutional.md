# BÁO CÁO KIỂM TOÁN ĐỊNH LƯỢNG CHUẨN TỔ CHỨC ALPHA v3.9
## STATISTICAL AUDIT (DSR, PBO, MONTE CARLO, WALD SPRT) & MICROSTRUCTURE GUARDS

**Khung Thời Gian:** `01/01/2022` – `30/11/2026` (IS: 2022–2024 | OOS: 2025–2026)  
**Cấu hình vốn chuẩn:** `$15,000.00` (50/50: `$7,500` 7-coin Crypto + `$7,500` MT5 `XAUUSD`)  
**Bảo toàn kế toán:** `Discrepancy = $0.000000` trên tất cả 5 kịch bản  
**Ngày kiểm định:** 2026-11-30 15:31 UTC  
**Biểu đồ HTML tương tác:** [v39_institutional_report.html](../reports/v39_institutional_report.html)

---

## I. SO SÁNH ĐỐI ĐẦU A/B 5 KỊCH BẢN (TOÀN KỲ & OUT-OF-SAMPLE)

| Kịch Bản | Vốn Cuối ($) | Net PnL ($) | Return (%) | Max DD (%) | Sharpe | PF | Số Lệnh | OOS PnL ($) | OOS DD (%) | OOS Sharpe | OOS PF |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **0. Alpha v3.8-B Baseline** | $24,520.70 | +$9,520.70 | +63.47% | 8.69% | 1.14 | 1.31 | 860 | +$2,661.20 | 8.69% | 0.7 | 1.18 |
| **1. + Vol Circuit Breaker** | $15,864.10 | +$864.10 | +5.76% | 10.7% | 0.19 | 1.04 | 675 | +$360.81 | 10.39% | 0.19 | 1.05 |
| **2. + Microstructure & Deadband** | $24,517.73 | +$9,517.73 | +63.45% | 8.7% | 1.14 | 1.31 | 860 | +$2,659.77 | 8.7% | 0.7 | 1.18 |
| **3. Alpha v3.9 Full** | $15,861.77 | +$861.77 | +5.75% | 10.7% | 0.19 | 1.04 | 675 | +$359.51 | 10.39% | 0.19 | 1.05 |
| **4. Alpha v3.9 Stress (1.5x)** | $15,345.87 | +$345.87 | +2.31% | 11.22% | 0.1 | 1.02 | 674 | +$201.35 | 10.58% | 0.13 | 1.03 |

---

## II. KẾT QUẢ KIỂM ĐỊNH THỐNG KÊ CHỐNG OVERFIT (STATISTICAL AUDIT)

- **Combinatorial Purged Cross-Validation (CPCV, S=16 khối, 12,870 tổ hợp):**
  - **Probability of Backtest Overfitting (PBO):** **`0.0000`** (Tiêu chuẩn: `< 0.25` -> **ĐẠT CHUẨN (PASS)**).

| Kịch Bản | DSR (M=12, >= 0.95) | MC MaxDD (P50 / P95 / P99) | MC CVaR 99% DD | P(DD >= 15%) | Wald SPRT OOS (Lambda_n) | D_KL (IS vs OOS) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **0. Alpha v3.8-B Baseline** | **0.7798** (FAIL) | 11.63% / 23.33% / 30.63% | 36.55% | 26.78% | -0.9 (OBSERVING) | 0.4683 (HIGH_DRIFT) |
| **1. + Vol Circuit Breaker** | **0.0873** (FAIL) | 14.08% / 28.67% / 36.44% | 40.37% | 44.5% | -4.68 (STOP_DRIFT_ALERT) | 0.0283 (STABLE) |
| **2. + Microstructure & Deadband** | **0.7798** (FAIL) | 11.64% / 23.33% / 30.64% | 36.56% | 26.78% | -0.91 (OBSERVING) | 0.4683 (HIGH_DRIFT) |
| **3. Alpha v3.9 Full** | **0.0873** (FAIL) | 14.08% / 28.68% / 36.44% | 40.38% | 44.5% | -4.68 (STOP_DRIFT_ALERT) | 0.0283 (STABLE) |
| **4. Alpha v3.9 Stress (1.5x)** | **0.0600** (FAIL) | 15.1% / 30.47% / 38.84% | 43.48% | 50.62% | -5.0 (STOP_DRIFT_ALERT) | 0.0271 (STABLE) |

---

## III. KẾT LUẬN GATEKEEPING & ĐỒNG BỘ HỆ THỐNG SỐNG

Tiêu chuẩn kích hoạt tự động trong `src/config/settings.py`: `Discrepancy = $0.000000`, `Max DD <= 8.69%`, `OOS Sharpe >= 0.7`, `OOS PF >= 1.18`, `DSR >= 0.95`, `PBO < 0.25`.

1. **Bộ lọc 1 — Volatility Circuit Breaker (BNS Jump + ATR3/ATR50 Schmitt Trigger):** **TẠM GIỮ TẮT (ENABLE=False)** — Lý do: MaxDD 10.7% > 8.69%, OOS Sharpe 0.19 < 0.7, OOS PF 1.05 < 1.18, DSR 0.0873 < 0.95
2. **Bộ lọc 2 — Microstructure Rollover, Dynamic Spread & SL Deadband:** **TẠM GIỮ TẮT (ENABLE=False)** — Lý do: MaxDD 8.7% > 8.69%, DSR 0.7798 < 0.95
3. **Tổng thể Alpha v3.9 Full:** **GIỮ CẤU HÌNH CHỌN LỌC** — Lý do: MaxDD 10.7% > 8.69%, OOS Sharpe 0.19 < 0.7, OOS PF 1.05 < 1.18, DSR 0.0873 < 0.95
