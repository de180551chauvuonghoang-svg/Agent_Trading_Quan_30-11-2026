# Quant Trading Agent (Crypto & Forex/Gold MT5) v2.0

Hệ sinh thái giao dịch định lượng đa tài sản, chịu lỗi cao (fault-tolerant) với kiến trúc phân tán kết hợp giữa Binance Futures Testnet/Live và MetaTrader 5 (MT5).

> 📘 **Tài liệu chiến lược & kết quả kiểm nghiệm:**
> - [Kế hoạch kiến trúc hệ thống](docs/quant_trading_agent_plan.md)
> - [Báo cáo so sánh Crypto Alpha v3.0 (1H) vs Alpha v3.5 (4H Multi-Asset)](docs/compare_v3_vs_v35.md)
> - [Báo cáo nghiên cứu định lượng & Backtest Vàng XAU/USD (IS/OOS)](docs/backtest_results_gold.md)

---

## 1. Chiến Lược Lõi: Alpha v3.5 (4H Multi-Asset Portfolio)

- **Danh mục 5 cặp thanh khoản cao nhất Binance Futures:** `BTCUSDT`, `ETHUSDT`, `SOLUSDT`, `BNBUSDT`, `XRPUSDT`.
- **Khung thời gian:** `4H` (tín hiệu chỉ kích hoạt khi nến 4H đóng hoàn toàn `is_closed=True`).
- **Logic vào lệnh (Option B - Donchian Trend Following):**
  - **Kênh Donchian (20/10):** Vào lệnh khi giá phá đỉnh 20 nến (Long) hoặc thủng đáy 20 nến (Short). Thoát lệnh khi chạm kênh thoát 10 nến.
  - **Macro Trend Filter:** Chỉ Long khi `Close > Daily EMA 200` (`shift(1)` chống Look-Ahead Bias). Chỉ Short khi `Close < Daily EMA 200`.
  - **Regime Filter:** Chỉ mở lệnh khi `ADX(14) >= 20.0` (thị trường có xu hướng mạnh, tránh sideway cắt lỗ liên tục).
- **Quản trị rủi ro danh mục (`src/risk/portfolio_risk_manager.py`):**
  - **Risk/Trade:** Cố định `0.75% Equity` tính theo khoảng cách Stop Loss `3.0x ATR`.
  - **Max Open Positions:** Tối đa `3` vị thế mở đồng thời trên toàn danh mục.
  - **Directional Cap:** Tối đa `2` vị thế cùng một chiều (Long hoặc Short) để triệt tiêu rủi ro tương quan sập chùm.
  - **Max Portfolio Leverage:** Tổng Notional `<= 2.5x Equity`.
  - **Daily Circuit Breaker:** Tự động khóa mở lệnh 24h khi chạm ngưỡng lỗ `4.0%` trong ngày.

---

## 2. Các Module Đã Triển Khai (Phase 2 - Paper Trading 24/7)

1. **Crypto WebSocket Live Ingestion (`src/data_ingestion/crypto_ws.py`):**
   - Lắng nghe luồng kết hợp (Combined Stream) 4H cho cả 5 đồng coin trên Binance Futures Testnet / Live.
   - Cơ chế Cold Start: Tự động tải trước 250 nến 1D (tính Daily EMA 200) và 120 nến 4H nạp vào bộ đệm In-Memory.
   - Tự động kết nối lại (Auto-Reconnect) với Exponential Backoff.
2. **Hard News Filter (`src/data_ingestion/news_filter.py`):**
   - Tự động nạp lịch kinh tế công khai từ ForexFactory JSON.
   - Khóa mở vị thế mới trước tin đỏ USD 30 phút và sau tin 15 phút.
3. **Binance Futures Executor (`src/execution/binance_executor.py`):**
   - Ký xác thực HMAC-SHA256, tự động gán `newClientOrderId` tiền định theo khung 4H (Idempotent 100%).
   - Tự động gửi lệnh bảo vệ `STOP_MARKET` (`closePosition=True`) ngay khi mở lệnh.
   - Tích hợp Kill-Switch khẩn cấp quét sạch vị thế thị trường.
4. **State Reconciler (`src/execution/reconciler.py`):**
   - Coi Binance Futures là nguồn chân lý duy nhất (Single Source of Truth - SSOT).
   - Tự động chạy định kỳ 60s và lúc khởi động để phát hiện: **Orphan Position**, **Ghost Position**, **Missing Stop Loss**.
5. **Alert Bot Đa Kênh (`src/notifications/alert_bot.py` & `discord_notifier.py`):**
   - Báo cáo thời gian thực qua Discord Webhook & Telegram Bot.
6. **MT5 Direct Connection Bridge:**
   - Tích hợp trực tiếp thư viện `MetaTrader5` trên Windows, sẵn sàng kết nối tài khoản demo `MetaQuotes-Demo`.

---

## 3. Cài Đặt & Sử Dụng

### 3.1. Cài đặt môi trường

Sử dụng `uv` (khuyên dùng) hoặc `pip`:

```powershell
# Tạo môi trường ảo và cài đặt thư viện
uv venv
.\.venv\Scripts\activate
uv pip install -e ".[dev,quant,mt5]"
```

### 3.2. Cấu hình file `.env`

Sao chép `.env.example` thành `.env` và điền các khóa API:
- `CRYPTO_API_KEY` & `CRYPTO_API_SECRET`: API Key Binance Futures Testnet (hoặc Live).
- `DISCORD_WEBHOOK_URL`: Webhook nhận thông báo giao dịch.
- `GROQ_API_KEY`: Groq API Key cho AI Macro analysis.
- `MT5_ACCOUNT`, `MT5_PASSWORD`, `MT5_SERVER`, `MT5_PATH`: Thông tin kết nối tài khoản MetaTrader 5.

### 3.3. Chạy Unit Tests

Toàn bộ 12 unit tests kiểm tra kế toán, đối soát trạng thái, idempotency và bộ lọc tin:

```powershell
.\.venv\Scripts\pytest.exe -v
```

### 3.4. Khởi chạy Paper Trading 24/7

```powershell
.\.venv\Scripts\python.exe src/main_paper.py
```
