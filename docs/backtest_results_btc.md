# Báo Cáo Định Lượng Backtest: BTC/USDT (1-Year Real Data)
**Ngày xuất báo cáo:** 2026-11-30 11:08:14  
**Chiến lược:** Multi-Timeframe Trend Following (4H EMA 30/75 Dual-Directional + Disaster ATR SL)  
**Phương pháp:** Event-Driven Bar-by-Bar (Khử hoàn toàn Look-Ahead Bias)  
**Ma sát thực tế:** Phí Taker 0.05% + Trượt giá Slippage 0.03%  

---

## 1. Bảng Chỉ Số Hiệu Suất Cốt Lõi (Key Performance Indicators)

| Chỉ số định lượng | Kết quả Chiến lược | Benchmark (Buy & Hold) | Ghi chú & Đánh giá |
| :--- | :--- | :--- | :--- |
| **Vốn ban đầu** | \$10,000.00 | \$10,000.00 | Vốn giả lập thực tế |
| **Vốn kết thúc** | \$20,025.05 | \$6,646.56 | Sau khi trừ toàn bộ phí & trượt giá |
| **Tổng Lợi Nhuận (Net Return)** | **+100.25%** | -33.53% | **Vượt trội +133.78%** so với thị trường |
| **Tỷ suất sinh lời năm (CAGR)** | **+100.41%** | - | Tăng trưởng kép hàng năm |
| **Mức sụt giảm tối đa (Max Drawdown)** | **13.63%** | > 35.0% | Kiểm soát rủi ro nhờ ATR Trailing Stop |
| **Sharpe Ratio (Annualized)** | **2.16** | - | Đánh giá hiệu suất trên rủi ro |
| **Sortino Ratio** | **3.79** | - | Biến động rủi ro giảm giá |
| **Calmar Ratio** | **7.37** | - | Tỷ số giữa CAGR và Max Drawdown |

---

## 2. Thống Kê Giao Dịch (Trade Execution Statistics)

| Tiêu chí | Giá trị |
| :--- | :--- |
| **Tổng số lệnh khớp** | **19** |
| **Số lệnh thắng / thua** | **8 Thắng / 11 Thua** |
| **Tỷ lệ thắng (Win Rate)** | **42.1%** |
| **Hệ số Lợi nhuận (Profit Factor)** | **3.00** |
| **Payoff Ratio (Lãi TB / Lỗ TB)** | **4.12R** |
| **Lợi nhuận trung bình / lệnh** | **\$+319.08** |

---

## 3. Nhật Ký 5 Lệnh Gần Nhất (Recent Trades Sample)
- 🟢 **BUY** @ 64,350.00 $\rightarrow$ Exit @ 77,202.54 | PnL: **$+2,740.93** (+19.91%) | Lý do: `REVERSAL` | Ra vào: 2026-08-19 04:00 $\rightarrow$ 2026-09-12 00:00
- 🔴 **SELL** @ 77,202.54 $\rightarrow$ Exit @ 80,908.13 | PnL: **$-793.48** (-4.85%) | Lý do: `REVERSAL` | Ra vào: 2026-09-12 00:00 $\rightarrow$ 2026-09-19 00:00
- 🟢 **BUY** @ 80,908.13 $\rightarrow$ Exit @ 81,750.99 | PnL: **$+154.64** (+0.99%) | Lý do: `REVERSAL` | Ra vào: 2026-09-19 00:00 $\rightarrow$ 2026-10-08 20:00
- 🔴 **SELL** @ 81,750.99 $\rightarrow$ Exit @ 84,108.20 | PnL: **$-461.68** (-2.93%) | Lý do: `EMERGENCY_SL` | Ra vào: 2026-10-08 20:00 $\rightarrow$ 2026-10-12 04:00
- 🔴 **BUY** @ 82,950.02 $\rightarrow$ Exit @ 82,214.79 | PnL: **$-143.14** (-0.94%) | Lý do: `REVERSAL` | Ra vào: 2026-10-22 04:00 $\rightarrow$ 2026-10-22 08:00
