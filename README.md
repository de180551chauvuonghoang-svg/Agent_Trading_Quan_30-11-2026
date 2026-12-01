# Quant Trading Agent (Crypto & Forex/Gold MT5) v2.0

Hệ sinh thái giao dịch định lượng đa tài sản, chịu lỗi cao (fault-tolerant) với kiến trúc phân tán kết hợp giữa Binance Futures Testnet/Live và MetaTrader 5 (MT5).

> 📘 **Tài liệu chiến lược & kết quả kiểm nghiệm:**
> - [Báo cáo Kiểm định Alpha v3.8-D (Gold 2-Tier Pyramid + Single-Coin Single-Order Crypto)](docs/backtest_results_v38d_gold_pyramid_single_crypto.md)
> - [Biểu đồ Trực quan HTML Kiểm định Alpha v3.8-D](reports/v38d_gold_pyramid_single_crypto.html)
> - [Báo cáo Kiểm định Tối ưu Lợi nhuận Alpha v3.8-C (<10% Max DD Cap)](docs/backtest_results_v38c_profit_upgrade.md)
> - [Biểu đồ Trực quan HTML Kiểm định Alpha v3.8-C](reports/v38c_profit_upgrade_report.html)
> - [Báo cáo Kiểm toán Chuẩn Tổ Chức Alpha v3.9 (Statistical Audit DSR/PBO/Monte Carlo & Guards)](docs/backtest_results_v39_institutional.md)
> - [Biểu đồ Trực quan HTML Kiểm toán Alpha v3.9 (Fan Chart & PBO)](reports/v39_institutional_report.html)
> - [Trích xuất Công thức Toán học & Hệ thống hóa `tmb_quant` (QM5H v1.0)](docs/knowledge_extracted_for_review.md)
> - [Báo cáo Kiểm toán Ổn định hóa Alpha v3.8 (Tối ưu rủi ro & Tái cân bằng 50/50: 2022–2026)](docs/backtest_results_v38_stabilization.md)
> - [Biểu đồ Trực quan HTML Kiểm toán Alpha v3.8](reports/v38_stabilization_report.html)
> - [Báo cáo Kiểm toán Mở rộng Alpha v3.7 (Nhồi lệnh Vàng đa tầng & Rổ 9 Coin 2022–2026)](docs/backtest_results_v37_expansion.md)
> - [Biểu đồ Trực quan HTML Kiểm toán Alpha v3.7](reports/v37_expansion_report.html)
> - [Kế hoạch kiến trúc hệ thống](docs/quant_trading_agent_plan.md)
> - [Báo cáo Kiểm toán MT5 Multi-Asset & Gatekeeping Alpha v3.6 (2022–2026)](docs/backtest_results_mt5_multi_v36.md)
> - [Báo cáo Kiểm toán Hợp nhất Toàn hệ thống (Crypto + Vàng MT5: 2022–2026)](docs/full_system_backtest_audit.md)
> - [Báo cáo Đối đầu Alpha v3.5 vs. Alpha v3.6 Upgrade (Pyramiding + Chandelier)](docs/compare_v35_vs_v36.md)
> - [Báo cáo so sánh Crypto Alpha v3.0 (1H) vs Alpha v3.5 (4H Multi-Asset)](docs/compare_v3_vs_v35.md)
> - [Báo cáo nghiên cứu định lượng & Backtest Vàng XAU/USD (IS/OOS)](docs/backtest_results_gold.md)
> - [Báo cáo nghiên cứu Alpha v4.0 (15m Mean-Reversion Scalping Vàng)](docs/backtest_results_gold_scalp_v4.md)

---

## 1. Chiến Lược Lõi Đa Thị Trường (Dual-Market Core Strategies)

### 1.1. Thị trường Crypto (Binance Futures) — Alpha v3.5
- **Danh mục 5 cặp thanh khoản cao nhất Binance Futures:** `BTCUSDT`, `ETHUSDT`, `SOLUSDT`, `BNBUSDT`, `XRPUSDT`.
- **Khung thời gian:** `4H` (tín hiệu chỉ kích hoạt khi nến 4H đóng hoàn toàn `is_closed=True`).
- **Logic vào lệnh (Donchian Trend Following):**
  - **Kênh Donchian (20/10):** Vào lệnh khi giá phá đỉnh 20 nến (Long) hoặc thủng đáy 20 nến (Short). Thoát lệnh khi chạm kênh thoát 10 nến.
  - **Macro Trend Filter:** Chỉ Long khi `Close > Daily EMA 200` (`shift(1)` chống Look-Ahead Bias). Chỉ Short khi `Close < Daily EMA 200`.
  - **Regime Filter:** Chỉ mở lệnh khi `ADX(14) >= 20.0` (thị trường có xu hướng mạnh, tránh sideway cắt lỗ liên tục).
- **Quản trị rủi ro danh mục (`src/risk/portfolio_risk_manager.py`):**
  - **Risk/Trade:** Cố định `0.75% Equity` tính theo khoảng cách Stop Loss `3.0x ATR`.
  - **Max Open Positions:** Tối đa `3` vị thế mở đồng thời trên toàn danh mục.
  - **Directional Cap:** Tối đa `2` vị thế cùng một chiều (Long hoặc Short).
  - **Max Portfolio Leverage:** Tổng Notional `<= 2.5x Equity`.
  - **Daily Circuit Breaker:** Tự động khóa mở lệnh 24h khi chạm ngưỡng lỗ `4.0%` trong ngày.

### 1.2. Thị trường Vàng CFD (MetaTrader 5) — Gold Option A (Chính thức)
- **Symbol:** `XAUUSD` (Contract Size = 100 oz / Lot).
- **Khung thời gian:** `4H` (Donchian 20/10 + Macro Daily EMA 200 + ADX 20 + ATR SL 3.0x).
- **Vốn thực nghiệm:** `$5,000.00` (khớp với tài khoản demo MT5).
- **Rủi ro mỗi lệnh:** Cố định `0.75% Equity` với bước nhảy lot `0.01` lot.
- **Bảo vệ rủi ro:** Gắn `request.sl` trực tiếp trên lệnh tại sàn, kèm magic number `202604` và comment định danh chu kỳ nến để chống gửi đúp lệnh (Idempotency).
- **Hiệu quả kiểm nghiệm:** Lợi nhuận toàn kỳ **+24.99%**, Sharpe **0.90**, Max Drawdown **16.46%**, Profit Factor **1.68**.

### 1.3. Nghiên Cứu Alpha v4.0 (15m Mean-Reversion Scalping Vàng)
- **Thiết kế:** Bollinger Bands (20, 2.2) + RSI(14) + Bộ lọc 4H ADX < 25 + Time-Stop 3h + Né Swap 20:45 UTC trên 100,000 nến 15m MT5.
- **Kết luận định lượng:** Bị **BÁC BỎ (REJECT)** khỏi hệ sinh thái live do ma sát Bid-Ask Spread tích lũy ($1,624.75 qua 988 lệnh) và đặc tính bùng nổ xu hướng (fat-tail breakout) của Vàng CFD. Hệ thống giữ vững 100% chiến lược lõi 4H Option A. (Xem chi tiết tại [Báo cáo Alpha v4.0](docs/backtest_results_gold_scalp_v4.md)).

### 1.5. Kiểm Chứng MT5 Multi-Asset & Cơ Chế Định Lượng Gatekeeping
- **Mục tiêu:** Mở rộng danh mục MT5 lên 3 tài sản đa dạng (`XAUUSD` Vàng, `USTEC` Chỉ số Công nghệ Mỹ, `USDJPY` Tiền tệ Forex) dùng chung quỹ vốn `$5,000.00`.
- **Kết quả Kiểm định & Tiêu chuẩn Gatekeeping:**
  - `XAUUSD`: Net PnL **+$2,439.89**, Profit Factor **1.85** ($\ge 1.10$), Win Rate 38.52% (31 lần nhồi) -> **PASSED & CHÍNH THỨC PHÊ DUYỆT**.
  - `USTEC`: Net PnL **-$716.79**, Profit Factor **0.74** ($< 1.10$) -> **REJECTED (BỊ LOẠI)** vì xu hướng Donchian 4H bị nhiễu do gáp phiên và biến động biên độ hẹp.
  - `USDJPY`: Net PnL **-$298.27**, Profit Factor **0.89** ($< 1.10$) -> **REJECTED (BỊ LOẠI)** do chi phí swap âm và tỷ lệ false breakout cao.
  - **Quyết định Triển khai Live/Paper Trading:** Áp dụng nghiêm ngặt nguyên tắc định lượng chống hindsight: `MT5_SYMBOLS` được khóa cứng là `["XAUUSD"]`.

### 1.7. Bản Nâng Cấp Toàn Diện Alpha v3.7 (Multi-Stage Pyramids, 9-Coin Basket & Loss Post-Mortem)
- **Nhồi lệnh Vàng đa tầng (2-Stage Pyramiding cho XAUUSD):**
  - **Tầng 1 (khi lãi mở $\ge +1.5R$ & phá đỉnh/đáy mới):** Dời SL lệnh gốc về Breakeven (+ phí), mở thêm **50% lot gốc** (SL `2.5x ATR`).
  - **Tầng 2 (khi lãi mở $\ge +2.5R$ & tiếp tục phá đỉnh/đáy mới):** Dời SL Tầng 1 về Breakeven, mở thêm **25% lot gốc** (SL `2.0x ATR`).
  - **Chandelier Trailing Stop ($\ge +3.0R$):** Dời SL toàn bộ cụm lệnh theo `2.0x ATR` một chiều.
  - **Hiệu quả định lượng:** Profit Factor tăng từ `1.64` lên `1.68`, Net Profit tăng từ `$2,081.55` lên `$2,325.83` (+11.7% Alpha boost), Max DD duy trì an toàn ở mức `15.05%` (< 18%).
- **Kiểm định & Phê chuẩn Rổ Altcoin Mở rộng (Gatekeeping 2022–2026):**
  - Đã kiểm tra 6 Altcoin thanh khoản cao nhất: `AVAXUSDT`, `LINKUSDT`, `DOGEUSDT`, `ADAUSDT`, `DOTUSDT`, `LTCUSDT`.
  - **Phê duyệt (APPROVED - 4 coin):** `LINKUSDT` (PF 1.17), `DOGEUSDT` (PF 1.36), `ADAUSDT` (PF 1.29), `LTCUSDT` (PF 1.17).
  - **Bác bỏ (REJECTED - 2 coin):** `AVAXUSDT` (PF 0.74, Net PnL -$2,306.23) và `DOTUSDT` (PF 0.81, Net PnL -$1,605.08) do bẫy whipsaw kéo dài làm suy giảm vốn. Việc loại bỏ 2 mã này đã bảo vệ danh mục khỏi -$3,911.31 sụt giảm vốn không đáng có.
  - **Danh mục Crypto chính thức (9 coin):** `BTC`, `ETH`, `SOL`, `BNB`, `XRP`, `LINK`, `DOGE`, `ADA`, `LTC`.
  - **Hiệu quả Hợp nhất Toàn hệ thống (9 Crypto + Vàng 2 tầng trên quỹ $15,000):** Lợi nhuận ròng **+$15,847.85 (+105.65%)**, 1,181 giao dịch, sai số đối soát tuyệt đối `Discrepancy = $0.000000`.
- **Hệ thống Phân Tích Lệnh Thua (Loss Post-Mortem Analytics):**
  - Tự động phân loại lệnh thua vào 5 nhóm nguyên nhân: `FALSE_BREAKOUT_WHIPSAW`, `PROFIT_GIVEBACK_PRE_BE`, `PYRAMID_PULLBACK_STOP`, `TREND_EXHAUSTION_CHOP`, `FEE_SWAP_DRAG`.
  - Đưa ra đề xuất định lượng (Actionable Quantitative Recommendations) để tinh chỉnh thông số hệ thống.
  - Hỗ trợ lưu trữ bài học kinh nghiệm (Lesson Notes) có xác thực PIN và xuất toàn bộ lịch sử ra file CSV chuẩn.

### 1.8. Bản Nâng Cấp Ổn Định Hóa Alpha v3.8 (Risk-Balanced & 50/50 Capital Rebalanced)
- **Mục tiêu:** Kéo giảm Max Drawdown toàn kỳ từ `24.01%` (v3.7) xuống vùng an toàn dưới `17%` và củng cố độ ổn định trên tập mù Out-of-Sample (2025–2026).
- **3 Cải tiến Quản trị Danh mục cốt lõi:**
  1. **Tinh gọn rổ Crypto (7 mã):** Loại bỏ `XRPUSDT` (PF 0.93) và `DOGEUSDT` (PF 0.96) bị bẫy whipsaw kéo tụt hiệu suất. Giữ 7 coin chất lượng cao: `BTC`, `ETH`, `SOL`, `BNB`, `ADA`, `LINK`, `LTC`.
  2. **Siết chặt Portfolio Heat Crypto:** Hạ rủi ro mỗi lệnh từ `1.20%` xuống **`0.90%` (`0.009`)**, siết `MAX_DIRECTIONAL_POSITIONS` từ `3` xuống **`2`** để tránh sụt chùm khi các coin biến động cùng pha.
  3. **Tái cân bằng vốn 50/50 ($7,500 Crypto + $7,500 Vàng):** Khai thác hệ số tương quan gần 0 giữa Vàng MT5 và Crypto Futures để tạo hiệu ứng bù trừ biến động tự nhiên.
- **Kết quả Kiểm toán Định lượng Đối đầu ($15,000 Vốn, 2022–2026):**
  - **Max Drawdown toàn kỳ:** Giảm ngoạn mục từ `24.01%` xuống chỉ còn **`8.69%`** (giảm **-63.8%** độ sâu sụt giảm), vượt xa chỉ tiêu đề ra (< 17%).
  - **Hiệu suất trên tập mù OOS (2025–2026):** Lợi nhuận OOS tăng gấp **3.3 lần** từ `+$455.14` lên **`+$1,532.81`** (+6.67%), Max DD OOS giữ chặt ở mức `8.69%` (so với `23.82%` của v3.7), Sharpe OOS tăng từ `0.14` lên `0.68`.
  - **Sharpe & Calmar:** Tỷ lệ Sharpe tăng từ `0.82` lên **`1.21`**, Calmar tăng từ `0.66` lên **`1.21`**, Profit Factor đạt **`1.29`**.
  - **Stress Test 1.5x ma sát:** Lợi nhuận ròng vẫn đạt **+$8,260.63 (+55.07%)**, Max Drawdown chỉ nhích nhẹ lên **8.79%**.
  - **Bảo toàn kế toán:** `Discrepancy = $0.000000` (Khớp tuyệt đối 100%).

### 1.9. Kiểm Định Chuẩn Tổ Chức Alpha v3.9 (Statistical Audit & Microstructure Guards)
- **Kiểm định thống kê chống Overfit (`src/backtest/statistical_audit.py`):**
  - **CPCV (16 khối, 12,870 tổ hợp):** `PBO = 0.0000` (`< 0.25` -> **PASS**, không bị overfit giữa IS và OOS).
  - **Circular Block Bootstrap (5,000 quỹ đạo, $b=10$):** MaxDD trung vị `11.63%`, P95 `23.33%`, P99 `30.63%`.
  - **Gatekeeping So sánh A/B trên Trend Breakout 4H:** Bộ lọc `Volatility Circuit Breaker` (`ATR3/ATR50 > 2.5` / BNS Jump) làm tụt OOS Sharpe (`0.70 -> 0.19`) vì chặn mất các điểm bứt phá xu hướng đầu sóng, nên được **giữ tắt (`False`)** theo quy chuẩn chống lọc quá tay.
- **Telemetry Giám Sát Sống:** Tích hợp **64-bit `GateRegister`** (`gate_mask`) trên Signal Radar & SQLite, kèm **Wald SPRT ($\Lambda_n$)** và **$D_{\text{KL}}$ Drift Alert** trực tiếp trên Web UI Tab Loss Post-Mortem.

---

## 2. Các Module Đã Triển Khai (Paper Trading Đa Thị Trường 24/7)

1. **Crypto WebSocket Live Ingestion (`src/data_ingestion/crypto_ws.py`):**
   - Lắng nghe luồng kết hợp (Combined Stream) 4H cho cả 5 đồng coin trên Binance Futures Testnet / Live.
   - Cơ chế Cold Start: Tự động tải trước 250 nến 1D và 120 nến 4H nạp vào bộ đệm.
2. **MT5 Live Feed & Polling (`src/data_ingestion/mt5_feed.py`):**
   - Kết nối trực tiếp MetaTrader 5 Terminal.
   - Cold Start 250 nến 1D + 120 nến 4H Vàng. Polling mỗi 5s phát hiện chính xác thời điểm nến 4H đóng hoàn toàn (không repaint).
3. **Bộ Lọc Tin Đỏ Chung (`src/data_ingestion/news_filter.py`):**
   - Tự động nạp lịch kinh tế công khai từ ForexFactory JSON.
   - Khóa mở vị thế mới trước tin đỏ USD 30 phút và sau tin 15 phút cho cả Crypto & Vàng.
4. **Execution Agents & Reconcilers:**
   - **Binance:** `src/execution/binance_executor.py` + `src/execution/reconciler.py` (HMAC SHA-256, `STOP_MARKET`, SSOT Reconcile).
   - **MT5:** `src/execution/mt5_executor.py` + `src/execution/mt5_reconciler.py` (Magic `202604`, `ORDER_FILLING_IOC`, Auto Lot Sizing 0.75%, Missing SL Auto-Repair).
5. **Điều Phối Viên Đa Thị Trường (`src/main_paper.py`):**
   - Chạy song song bất đồng bộ qua `asyncio.gather`. Dễ dàng bật/tắt từng thị trường qua `ENABLE_CRYPTO` và `ENABLE_GOLD`.
   - Quản lý Kill-Switch khẩn cấp qua Redis: lập tức quét sạch vị thế trên cả Binance và MT5.
6. **Alert Bot Đa Kênh (`src/notifications/alert_bot.py`):**
   - Báo cáo thời gian thực qua Discord Webhook & Telegram Bot.

7. **Cơ Sở Dữ Liệu SQLite WAL Mode (`src/database/sqlite_store.py`):**
   - Lưu trữ cục bộ tại `data/trading_bot.db` với cấu hình chống khóa file đồng thời (`PRAGMA journal_mode=WAL;`, `PRAGMA synchronous=NORMAL;`, `timeout=30.0`).
   - 3 bảng chuẩn hóa: `closed_trades` (lịch sử lệnh, PnL, R-multiple, Pyramid), `equity_snapshots` (đường cong vốn 15 phút/lần), và `system_events` (sự kiện Breakeven, Pyramid, Chandelier, Kill-Switch).
8. **Web UI / UX Control Center (`src/api/server.py` & `web/`):**
   - **Giao diện Trading Desk Dark Mode:** `#0B0E14` (nền), `#131822` (thẻ), `#1E2636` (viền) xây dựng bằng React 18, TypeScript, Tailwind CSS, Recharts và Lucide Icons.
   - **Backend FastAPI + WebSocket:** Tích hợp trực tiếp vào `src/main_paper.py`, phục vụ REST API và stream dữ liệu 2 giây/lần qua WebSocket `/ws/live`.
   - **Bảo mật:** Mọi lệnh điều khiển nhạy cảm (Đóng lệnh, Bật/tắt Auto-Entry, Kill-Switch) yêu cầu mã PIN qua header `X-Dashboard-Pin` (mặc định: `1234`).
   - **Khởi động 1-Click:** Tệp `start_dashboard.bat` tự động khởi chạy đồng bộ toàn bộ Bot + SQLite + Backend + Frontend tại `http://localhost:8000`.
9. **Signal Radar & Entry Readiness Scanner (`src/api/signal_radar.py` & `web/src/components/SignalRadar.tsx`):**
   - Quét thời gian thực bộ đệm nến `4H`/`1D` và giá live của toàn bộ **8 mã** (7 Crypto + `XAUUSD`) mỗi 3 giây không gây tải mạng.
   - Tính toán `readiness_score` (0–100%), khoảng cách tới cản Donchian 20 (`%` & `ATR`), điều kiện `EMA200`, `ADX >= 20`, và kiểm tra chốt chặn danh mục (`MAX_DIRECTIONAL_POSITIONS = 2`, `News Blackout`).
   - Phát cảnh báo Live Breakout Banner kèm đếm ngược giờ đóng nến 4H, và hiển thị dự báo mốc tiếp theo (`BE / Nhồi Tầng 1 / Nhồi Tầng 2 / Chandelier`) ngay trên từng lệnh đang mở.

---

## 3. Cài Đặt & Khởi Chạy

### 3.1. Cài đặt môi trường

```powershell
uv venv
.\.venv\Scripts\activate
uv pip install -e ".[dev,quant,mt5]"
```

### 3.2. Cấu hình file `.env`

Sao chép `.env.example` thành `.env`:
```ini
ENABLE_CRYPTO=true
ENABLE_GOLD=true

# Binance Futures Testnet
CRYPTO_API_KEY=your_binance_key
CRYPTO_API_SECRET=your_binance_secret
CRYPTO_TESTNET=true

# MetaTrader 5 Demo
MT5_ACCOUNT=116417882
MT5_PASSWORD=DbOk-0Jk
MT5_SERVER=MetaQuotes-Demo
MT5_PATH=C:/Program Files/MetaTrader 5/terminal64.exe

# Web UI Dashboard & PIN
ENABLE_WEB_UI=true
WEB_UI_PORT=8000
DASHBOARD_PIN=1234
SQLITE_DB_PATH=data/trading_bot.db

# Discord Webhook
DISCORD_WEBHOOK_URL=https://discord.com/api/webhooks/...
```

### 3.3. Chạy Toàn Bộ Unit Tests (49 Tests Độc Lập — 100% PASS)

```powershell
.\.venv\Scripts\pytest.exe -v
```

### 3.4. Khởi Chạy Dashboard 1-Click (Bot + SQLite + Web UI)

Cách 1: Nhấp đúp chuột hoặc chạy file script Windows:
```powershell
.\start_dashboard.bat
```
*(Hệ thống sẽ tự động mở trình duyệt tại `http://localhost:8000`)*

Cách 2: Khởi chạy trực tiếp từ dòng lệnh Python:
```powershell
.\.venv\Scripts\python.exe -m src.main_paper
```

Cách 3: Chạy chế độ **Live Hot-Reload Dev Mode** (Tự động cập nhật Web & Bot khi sửa code, không cần chạy lại `.bat`):
```powershell
.\start_dev.bat
```
*(Tự động chạy song song Bot + FastAPI Backend Auto-Reload via `scripts/dev_runner.py` và Vite HMR tại `http://localhost:5173`. Mọi chỉnh sửa ở `web/src/` hay `src/` sẽ tự động cập nhật real-time!)*
