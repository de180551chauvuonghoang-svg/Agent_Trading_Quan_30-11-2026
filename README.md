# Quant Trading Agent (Crypto & Vàng - XAU/USD) v2.0

Hệ sinh thái giao dịch định lượng đa tài sản, chịu lỗi cao (fault-tolerant) và phân tán (distributed hybrid architecture).

> 📘 **Bản kế hoạch kiến trúc chi tiết v2.0**: Xem đầy đủ tại [docs/quant_trading_agent_plan.md](docs/quant_trading_agent_plan.md).

---

## 1. Kiến Trúc Phân Tách Hệ Điều Hành

- **Linux Core Engine (Ubuntu LTS):**
  - Chạy toàn bộ Data Ingestion (Crypto WebSocket, Hard News Filter).
  - Thuật toán định lượng (VectorBT & NautilusTrader backtest model).
  - Risk Management & Correlation Guard.
  - State Reconciliation Loop & Deterministic Idempotency (`client_order_id`).
  - Redis In-Memory Bus, TimescaleDB, Telegram Bot & Soft LLM Worker.
- **Windows MT5 Execution Bridge (Windows Server):**
  - Microservice độc lập kết nối trực tiếp với MetaTrader 5 Terminal.
  - Stream tick Bid/Ask của XAU/USD sang Linux Core qua ZeroMQ PUB.
  - Nhận lệnh thực thi (`OrderSend`, `OrderModify`, `OrderClose`) từ Linux Core qua ZeroMQ REQ.
  - Kết nối bảo mật giữa 2 node thông qua VPN nội bộ (Tailscale/WireGuard).

---

## 2. Quy Trình Backtest 2 Bước (Two-Tier Backtesting)
1. **VectorBT PRO:** Quét không gian tham số và sàng lọc ý tưởng chiến lược nhanh (vectorized).
2. **NautilusTrader (Event-Driven):** Mô phỏng vi cấu trúc thực tế với dữ liệu Tick Bid/Ask (Dukascopy cho XAU/USD), tính toán chính xác giãn spread lúc tin đỏ, phí Maker/Taker, Funding Rate chu kỳ 8h và trượt giá.

---

## 3. Lộ Trình Triển Khai Cuốn Chiếu (Single-Market MVP)
- **Phase 1 – 3:** Hoàn thiện và chạy thực chiến có lợi nhuận trên **thị trường Crypto** (thuần Linux).
- **Phase 4 – 6:** Mở rộng tích hợp **Windows MT5 Bridge** và chiến lược giao dịch Vàng (XAU/USD).

---

## 4. Cấu Trúc Thư Mục Dự Án

```text
AgentTradingBot/
├── config/
│   ├── settings.py           # Cấu hình Pydantic Settings
│   └── .env.example          # Mẫu biến môi trường
├── docs/
│   └── quant_trading_agent_plan.md # Bản đặc tả kiến trúc chi tiết
├── src/
│   ├── agents/               # Data, Strategy, Risk, Execution Agents
│   ├── connectors/           # Crypto (CCXT) & Gold (MT5 Bridge Client)
│   ├── backtest/             # VectorBT & NautilusTrader simulation
│   └── utils/                # Logger, helpers, notification
├── main.py                   # Điểm khởi chạy hệ thống
├── requirements.txt          # Thư viện phụ thuộc
└── README.md
```

---

## 5. Bắt Đầu Nhanh
1. Cài đặt môi trường ảo:
   ```bash
   python -m venv venv
   source venv/bin/activate  # Trên Linux
   # hoặc .\venv\Scripts\activate trên Windows
   ```
2. Cài đặt thư viện:
   ```bash
   pip install -r requirements.txt
   ```
3. Cấu hình file môi trường:
   ```bash
   cp config/.env.example config/.env
   ```
