# Quant Trading Agent (Crypto & Forex/Gold MT5) v2.0

Hệ sinh thái giao dịch định lượng đa tài sản, chịu lỗi cao (fault-tolerant) với kiến trúc phân tán kết hợp giữa Binance Futures Testnet/Live và MetaTrader 5 (MT5).

> 📘 **Tài liệu chiến lược & kết quả kiểm nghiệm:**
> - [Kế hoạch kiến trúc hệ thống](docs/quant_trading_agent_plan.md)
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

### 1.4. Bản Nâng Cấp Alpha v3.6 (Trend Scaling + Risk-Free Pyramiding + Chandelier Trailing Stop)
- **Cơ chế cốt lõi:**
  - **Risk Scaling & Leverage:** Nâng Risk lên `1.20% Equity/lệnh`, nới trần Leverage lên `3.5x`.
  - **Risk-Free Pyramiding:** Tự động dời SL về `Breakeven` (+ phí) khi lãi $\ge +1.5R$; nhồi thêm 1 lệnh (`50% volume`, SL `2.5x ATR`) khi nến đóng vượt đỉnh/đáy mới.
  - **Chandelier Trailing Stop:** Kích hoạt bám đỉnh/đáy `2.0x ATR(14)` khi lãi $\ge +3.0R$ (ratchet một chiều), khóa chặt lợi nhuận sóng dài.
- **Hiệu quả toàn hệ thống ($15,000 vốn ban đầu: 2022–2026):**
  - Lợi nhuận tăng vọt từ **+43.45%** ($21,517.79) lên **+73.11%** (**$25,966.12** — lãi ròng **+$10,966.12**).
  - Khớp thành công **81 lệnh nhồi Pyramid**.
  - Sống sót qua Stress Test 1.5x ma sát: Lợi nhuận vẫn đạt **+59.03%** ($23,854.31) với Sharpe 0.88.
  - Xem chi tiết tại [Báo cáo Alpha v3.6](docs/compare_v35_vs_v36.md) và [Interactive Tearsheet HTML](reports/compare_v35_vs_v36.html).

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

# Discord Webhook
DISCORD_WEBHOOK_URL=https://discord.com/api/webhooks/...
```

### 3.3. Chạy Toàn Bộ Unit Tests

```powershell
.\.venv\Scripts\pytest.exe -v
```

### 3.4. Khởi chạy Hệ Thống Song Song 24/7

```powershell
.\.venv\Scripts\python.exe src/main_paper.py
```
