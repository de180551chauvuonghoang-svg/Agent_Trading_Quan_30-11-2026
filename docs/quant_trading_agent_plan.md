# Bản Kế Hoạch Kiến Trúc & Triển Khai: Hệ Thống Quant Trading Agent Đa Tài Sản (Crypto & Vàng - XAU/USD) v2.0
**Chuyên ngành:** Quantitative System Architecture & High-Performance Algorithmic Trading  
**Phiên bản:** 2.0 (Production-Ready Architecture)  
**Mục tiêu:** Vận hành hệ sinh thái giao dịch tự hành, chịu lỗi cao (fault-tolerant), loại bỏ hoàn toàn các thiên kiến dữ liệu (biases) và độ trễ thực thi trên thị trường Crypto và Vàng (XAU/USD).

---

## 1. Phân Tích Định Lượng & Cơ Chế Vi Cấu Trúc Thị Trường

Để một hệ thống giao dịch tự động sống sót khi triển khai thực tế (Live Execution), thuật toán phải thích ứng với cấu trúc thanh khoản và ma sát giao dịch (market friction) hoàn toàn khác biệt giữa hai tài sản:

| Tiêu chí | Thị trường Crypto (BTC/USDT, ETH/USDT) | Thị trường Vàng Spot / CFD (XAU/USD) |
| :--- | :--- | :--- |
| **Hệ điều hành tối ưu** | **Linux (Ubuntu LTS)** - Chuẩn microservices & async I/O | **Windows Server** (Bắt buộc cho MetaTrader 5 Desktop Client) |
| **Phiên giao dịch & Thanh khoản** | 24/7/365 liên tục. Biến động theo dòng tiền ETF và thanh lý đòn bẩy (liquidation cascades). | 24/5 (Đóng cửa cuối tuần). Giãn spread cực mạnh vào phiên giao thoa ngày (21:55 - 22:15 GMT rollover). |
| **Cơ chế khớp lệnh** | Central Limit Order Book (CLOB) - Hỗ trợ Limit Post-Only, Maker/Taker rebates. | ECN/STP/Dealing Desk - Khớp lệnh theo báo giá Bid/Ask của Liquidity Provider (LP). |
| **Mô hình ma sát (Friction & Slippage)** | - Maker fee (-0.005% đến 0.02%), Taker fee (0.04% - 0.07%).<br>- Funding Rate chu kỳ 8h (ảnh hưởng trực tiếp vị thế dài hạn). | - Floating Spread (co giãn từ 1.0 pip lúc bình ổn lên 15 - 30+ pips lúc ra tin đỏ).<br>- Phí qua đêm (Swap Triple vào thứ Tư). |
| **Giao thức kết nối** | WebSocket duplex + REST API (CCXT, native async SDK). | MT5 Python IPC (cục bộ trên Windows) hoặc FIX Protocol 4.4. |
| **Tác động vĩ mô** | Dòng vốn On-chain, Chỉ số DXY, Tương quan chéo Tech Stocks (Nasdaq). | Lãi suất thực (US10Y - TIPS), USD Index (DXY), Lạm phát (CPI, PPI), Báo cáo NFP, FOMC. |

---

## 2. Kiến Trúc Hệ Thống Phân Tán (Hybrid Distributed Architecture)

### 2.1. Phân Tách Hạ Tầng: Linux Core Engine vs. Windows MT5 Bridge
Xung đột cốt lõi: Thư viện `MetaTrader5` chính thức của MetaQuotes **chỉ chạy trên Windows C-runtime DLL**, trong khi toàn bộ hạ tầng Data Science, TimescaleDB, Redis, async I/O, và Docker container chạy tối ưu trên Linux.

**Giải pháp:** Tách kiến trúc thành **2 Node độc lập** kết nối qua mạng nội bộ bảo mật (WireGuard / Tailscale VPN hoặc mTLS):
1. **Linux Core Engine (Ubuntu 22.04 LTS VPS):** Đóng vai trò bộ não tập trung (Master Brain).
2. **Windows Execution Bridge (Windows Server 2022 VPS):** Đóng vai trò vệ tinh thực thi (Slave Gateway) phục vụ riêng cho MT5.

```mermaid
flowchart TD
    subgraph Windows_Node ["Windows Server VPS: MT5 Execution Bridge"]
        MT5_Term["MetaTrader 5 Terminal\n(Broker ECN/STP Account)"]
        Bridge_Svc["MT5 Bridge Microservice\n(ZeroMQ PUB Tick Stream + FastAPI / gRPC Order API)"]
        MT5_Term <-->|IPC Shared Memory| Bridge_Svc
    end

    subgraph Linux_Node ["Linux VPS (Ubuntu 22.04 LTS): Quant Core Engine"]
        subgraph Data_Layer ["Data Ingestion & Event Stream"]
            C_WS["Nautilus Live / CCXT WS Engine\n(Binance/Bybit L2 Book & Trades)"]
            News_Engine["Hard News Filter\n(ForexFactory Public JSON Endpoint)"]
            Timescale["TimescaleDB\n(Historical Ticks & OHLCV)"]
            Redis_Bus["Redis In-Memory\n(L1 Cache & Pub/Sub Bus)"]
        end

        subgraph Strategy_Layer ["Intelligence & Strategy Subsystem"]
            Macro_LLM["Macro Sentiment Agent\n(Background Cron - Pydantic Schema)"]
            Alpha_Crypto["Nautilus Crypto Strategy Engine\n(Same Strategy for Backtest & Live)"]
            Alpha_Gold["Gold Quant Engine\n(Session Liquidity / SMC / Mean-Rev)"]
            Strat_Router["Strategy Orchestrator"]
        end

        subgraph Risk_Layer ["Risk & Capital Allocation Layer"]
            Risk_Engine["Risk Management Agent\n(Kelly, ATR SL, VaR, Max DD Breaker)"]
            Correlation_Guard["Asset Correlation Guard\n(BTC vs XAU Exposure Filter)"]
        end

        subgraph Execution_Layer ["Order Execution & State Manager"]
            Recon_Loop["State Reconciliation Loop\n(Runs every 30s + Cold Start)"]
            Idempotency["Idempotency Engine\n(Deterministic ClOrdId)"]
            Crypto_Exec["Nautilus Crypto Live Adapter\n(Direct Binance/Bybit Execution)"]
            Gold_Exec["Gold Bridge Client\n(FastAPI / gRPC Client with Timeout)"]
        end

        subgraph Ops_Layer ["Monitoring & Operations"]
            Tele_Bot["Telegram Alert & Ops Bot"]
            FastAPI_Admin["Internal Admin & Metrics API"]
        end
    end

    %% Network Connections
    Bridge_Svc -->|ZeroMQ PUB/SUB: Tick Stream| Redis_Bus
    Gold_Exec <-->|FastAPI REST / gRPC with Timeout & ClOrdId| Bridge_Svc
    C_WS --> Redis_Bus
    News_Engine -->|Cache Events with TTL| Redis_Bus
    Redis_Bus --> Timescale
    Redis_Bus --> Strat_Router
    Macro_LLM -.->|Periodic Soft Bias| Strat_Router
    Strat_Router --> Alpha_Crypto & Alpha_Gold
    Alpha_Crypto & Alpha_Gold --> Risk_Engine
    Risk_Engine --> Correlation_Guard
    Correlation_Guard --> Idempotency
    Idempotency --> Crypto_Exec & Gold_Exec
    Recon_Loop <-->|Sync Open Positions| Redis_Bus
    Crypto_Exec <-->|REST/WS Orderbook| Recon_Loop
    Gold_Exec <-->|Query Broker MT5 State| Recon_Loop
    Execution_Layer --> Tele_Bot
```

---

## 3. Thiết Kế Chi Tiết Từng Module & Khắc Phục Lỗ Hổng Thực Chiến

### 3.1. Khắc Phục Bẫy Backtesting (Look-Ahead Bias & Slippage Traps)

Quy trình nghiên cứu định lượng bắt buộc tuân thủ phương pháp tiếp cận 2 giai đoạn (**Two-Tier Validation**):

```mermaid
flowchart LR
    Ideation["Ý tưởng Chiến lược"] --> Step1["Giai đoạn 1: VectorBT PRO\n- Quét tham số đa biến\n- Sàng lọc nhanh (Vectorized)\n- Loại bỏ 90% ý tưởng rác"]
    Step1 --> Step2["Giai đoạn 2: NautilusTrader\n- Event-Driven Tick-by-Tick\n- Khớp lệnh Limit/Market theo Orderbook\n- Trừ phí Maker/Taker, Funding Rate & Slippage"]
    Step2 --> StressTest["Stress Testing\n- Dukascopy Tick Bid/Ask (XAU)\n- Kiểm tra dãn spread lúc tin đỏ\n- Walk-Forward Analysis"]
    StressTest --> Production["Triển khai Paper / Live"]
```

#### Quy Tắc Chống Thiên Kiến & Giả Lập Thực Tế:
1. **Dữ liệu Vàng (XAU/USD):** Nghiêm cấm dùng dữ liệu nến M1 đơn giá (Close only) để backtest. Bắt buộc nạp dữ liệu **Tick Bid/Ask cấp độ mili-giây** (nguồn Dukascopy hoặc TrueFX).
   - Mô phỏng độ giãn spread: Tự động cộng thêm mức giãn spread thực nghiệm từ $1.2$ pips lên $15.0 - 25.0$ pips trong khoảng thời gian $\pm 15$ phút quanh các sự kiện tin tức mức độ cao (High Impact).
   - Mô phỏng phí Swap qua đêm vào lúc 00:00 (giờ máy chủ).
2. **Quy tắc Chống Look-Ahead Bias cho Smart Money Concepts (SMC) & Liquidity Sweep:**
   - Điểm *Swing High / Swing Low* và thanh khoản bị quét (Liquidity Sweep) chỉ được hệ thống ghi nhận hợp lệ **sau khi nến xác nhận đã đóng hoàn toàn ($Bar_{close}$)**.
   - Tuyệt đối không sinh tín hiệu dựa trên trạng thái biến động nội nến ($Bar_{current}$ chưa hoàn tất), ngăn chặn hiện tượng repaint tín hiệu trong backtest.
3. **Mô phỏng Crypto Funding Rate & Phí Maker/Taker:**
   - Trong NautilusTrader, thiết lập vị thế Futures tự động khấu trừ hoặc nhận Funding Rate mỗi 8 tiếng ($00:00, 08:00, 16:00$ UTC) dựa trên lịch sử Funding thực tế của Binance/Bybit.

---

### 3.2. Cơ Chế State Reconciliation & Bảo Đảm Tính Bất Khả Biến (Idempotency)

Trong môi trường live trading, sự cố mạng, timeout WebSocket hoặc restart dịch vụ là điều tất yếu. Để bảo toàn vốn, hệ thống áp dụng cơ chế quản lý trạng thái khắt khe:

#### 1. Định Danh Lệnh Bất Khả Biến (Idempotency via `client_order_id`):
Mọi lệnh gửi đi từ hệ thống bắt buộc phải mang một `client_order_id` sinh ra theo thuật toán tiền định:
$$\text{cl\_ord\_id} = \text{Hash}(\text{StrategyID} + \text{Symbol} + \text{Timestamp\_Bucket} + \text{UUID4[:8]})$$
- **Crypto:** Truyền vào tham số `newClientOrderId` trên Binance/Bybit. Nếu kết nối bị ngắt và hệ thống gửi lại, sàn sẽ từ chối lệnh trùng (Reject Duplicate), loại bỏ 100% rủi ro khớp đúp vị thế.
- **Vàng (MT5):** Gán mã nhận diện vào trường `magic_number` kết hợp với chuỗi định danh tại trường `comment` của struct `MqlTradeRequest`.

#### 2. Vòng Lặp Đối Soát Trạng Thái (State Reconciliation Loop):
- **Chu kỳ chạy:** Định kỳ mỗi $30 - 60$ giây và **bắt buộc kích hoạt ngay lập tức tại thời điểm Cold Start (khởi động lại hệ thống)**.
- **Nguyên lý Single Source of Truth (SSoT):** Sàn giao dịch và Broker MT5 là nguồn chân lý duy nhất, không phải cơ sở dữ liệu nội bộ.
- **Quy trình xử lý sai lệch (Desync Handler):**
  1. Truy vấn toàn bộ danh sách lệnh chờ (`open_orders`) và vị thế mở (`positions`) từ sàn và broker.
  2. So sánh đối chiếu với trạng thái lưu trữ trong Redis In-Memory.
  3. **Phát hiện Vị thế "Ma" (Orphan Position):** Nếu tồn tại vị thế trên sàn nhưng Redis không ghi nhận $\rightarrow$ Lập tức kích hoạt cảnh báo khẩn cấp Telegram, đồng thời đưa vị thế vào diện quản lý rủi ro khẩn cấp hoặc đóng lệnh nếu cấu hình bảo vệ được kích hoạt.
  4. **Phát hiện Lệnh "Treo" (Ghost Order):** Nếu Redis ghi nhận lệnh đang mở nhưng sàn báo đã hủy $\rightarrow$ Đồng bộ lại trạng thái Redis về `CANCELLED`.

---

### 3.3. Tái Thiết Kế Phân Tầng Tin Tức: Hard Filter vs. Soft LLM Filter

Hệ thống tách biệt hoàn toàn giữa cơ chế bảo vệ cơ học (Deterministic Guard) và cơ chế phân tích xác suất (Probabilistic AI):

```mermaid
flowchart TD
    subgraph Hard_Filter ["1. Hard Filter (Cơ học - Bắt buộc - 100% Deterministic)"]
        Cal_API["Economic Calendar Scraper\n(ForexFactory / Investing JSON)"] --> Event_Check{"Sự kiện Đỏ?\n(CPI, NFP, FOMC)"}
        Event_Check -->|Trong khoảng T-30m đến T+15m| Freeze["KHÓA MỞ LỆNH MỚI\n- Kích hoạt ATR Wide-Trailing Stop\n- Không phụ thuộc vào LLM"]
        Event_Check -->|Ngoài khung tin| Normal["Cho phép kiểm tra tín hiệu bình thường"]
    end

    subgraph Soft_Filter ["2. Soft Filter (Phân tích bối cảnh vĩ mô bằng LLM)"]
        Macro_Data["Dữ liệu Vĩ mô (Chu kỳ 1 - 4 Giờ):\n- Chỉ số DXY, Lợi suất US10Y\n- Crypto Fear & Greed Index\n- Tóm tắt tiêu đề tin tức Bloomberg/Reuters"] --> LLM_Worker["LLM Worker Node\n(Gemini 1.5 Pro / Claude 3.5 Sonnet)"]
        LLM_Worker --> Pydantic_Parse{"Ép kiểu Pydantic Schema\nJSON Output"}
        Pydantic_Parse -->|Hợp lệ| Cache_Regime["Ghi đè Macro Regime vào Redis:\n- Regime: Risk-On / Risk-Off / Neutral\n- Volatility Bias: Low / Med / High"]
        Pydantic_Parse -->|Lỗi Schema / Timeout > 5s| Fallback["Fallback Mặc định An Toàn:\nRegime = Neutral\nVolatility = Medium"]
    end
```

#### Định dạng Schema Pydantic cho Soft LLM Worker:
```python
from pydantic import BaseModel, Field
from typing import Literal

class MacroRegimeOutput(BaseModel):
    regime: Literal["RISK_ON", "RISK_OFF", "NEUTRAL"] = Field(
        description="Chế độ thị trường tổng thể dựa trên tương quan DXY và dòng tiền"
    )
    crypto_sentiment: Literal["BULLISH", "BEARISH", "NEUTRAL"]
    gold_bias: Literal["BULLISH", "BEARISH", "NEUTRAL"]
    volatility_risk: Literal["LOW", "MEDIUM", "HIGH", "EXTREME"]
    exposure_multiplier: float = Field(
        ge=0.0, le=1.0, description="Hệ số co giãn tỷ trọng lệnh (0.0: dừng mở lệnh, 1.0: tối đa)"
    )
    rationale: str = Field(max_length=200, description="Tóm tắt lý do ngắn gọn")
```

---

## 4. Tech Stack Chuyên Dụng Cho Production

| Thành phần | Công nghệ tiêu chuẩn | Vai trò kỹ thuật & Khắc phục rủi ro |
| :--- | :--- | :--- |
| **Hạ tầng Server** | **Linux VPS** (Core) + **Windows VPS** (MT5) | Tách biệt hoàn toàn môi trường, kết nối bảo mật qua Tailscale/WireGuard VPN |
| **Giao tiếp IPC Đa Nền tảng** | **ZeroMQ PUB/SUB** (Stream tick) + **FastAPI (REST) / gRPC** (Gửi lệnh) | ZeroMQ PUB/SUB stream tick XAU/USD độ trễ micro-giây; luồng lệnh dùng REST/gRPC kèm Timeout 3-5s & `client_order_id` chống deadlock REQ/REP |
| **Crypto Engine & Execution** | `NautilusTrader` Live Adapter (Binance/Bybit) | Dùng chung 1 codebase chiến lược cho cả Backtest và Live Trading, loại bỏ rủi ro lệch hành vi (behavioral mismatch) |
| **Hard News Ingestion** | ForexFactory Public JSON Endpoint (`ff_calendar_thisweek.json`) | Lấy dữ liệu cấu trúc trực tiếp không scrape HTML, tự động parse qua Pydantic và cache vào Redis với TTL |
| **Gold Connector** | `MetaTrader5` SDK (Python 3.11 trên Windows) | Giao tiếp trực tiếp với Core MT5 Terminal qua IPC nội bộ |
| **CSDL Chuỗi Thời Gian** | `TimescaleDB` (PostgreSQL Engine) | Lưu trữ tick-level data, chunk time partitioning tối ưu tốc độ truy vấn lịch sử |
| **Trạng Thái & Message Bus** | `Redis` (Cluster/Sentinel Ready) | Lưu trữ Order Cache, Pub/Sub tín hiệu giữa các Agent với độ trễ micro-giây |
| **Backtesting Engine** | `VectorBT PRO` + `NautilusTrader` | Quy trình 2 bước: Sàng lọc ý tưởng tốc độ cao $\rightarrow$ Kiểm chứng chi tiết theo sự kiện |
| **Quản trị Luồng Task** | `Asyncio` + `Celery` / `ARQ` (Redis Backend) | Điều phối các task định kỳ (News fetch, LLM regime check, State reconciliation) |
| **Xác thực Schema** | `Pydantic v2` | Đảm bảo tính toàn vẹn kiểu dữ liệu của tín hiệu, cấu hình và phản hồi từ LLM |
| **Giám sát & Vận hành** | `Loguru` + `Telegram Bot` + `Prometheus/Grafana` | Ghi log bất đối xứng, gửi cảnh báo PnL, vị thế mở và tiếp nhận lệnh Kill-Switch |

---

## 5. Lộ Trình Triển Khai Cuốn Chiếu (Phased Rollout Roadmap)

> [!IMPORTANT]
> Loại bỏ hoàn toàn phương pháp phát triển song song cả hai thị trường ngay từ đầu. Áp dụng chiến lược **Single-Market MVP**: Hoàn thiện toàn diện quy trình trên **Crypto (môi trường Linux thuần túy)** trước, sau đó mới tích hợp **Hạ tầng Cầu nối Windows MT5** cho Vàng.

```mermaid
flowchart TD
    P1["Phase 1: Crypto Data, Engine & Backtest (Tuần 1 - 3)"] --> P2["Phase 2: Risk Guard, Paper Trading Crypto (Tuần 4 - 5)"]
    P2 --> P3["Phase 3: Live Trading Crypto Vốn Nhỏ & Ổn Định Vận Hành (Tuần 6 - 7)"]
    P3 --> P4["Phase 4: Xây Dựng Windows MT5 Bridge & Pipeline Vàng (Tuần 8 - 10)"]
    P4 --> P5["Phase 5: Kiểm Chứng Dukascopy & Paper Trading XAU/USD (Tuần 11 - 12)"]
    P5 --> P6["Phase 6: Multi-Asset Live Trading Hoàn Chỉnh (Tuần 13+)"]
```

### Phase 1: Nền Tảng Hạ Tầng Linux, Data Crypto & Backtesting (Tuần 1 – 3)
- [ ] Khởi tạo môi trường phát triển trên Linux (Docker, Python 3.11, TimescaleDB, Redis).
- [ ] Viết Module kết nối Crypto Ingestion qua WebSocket (`CCXT Pro`) lưu trữ nến và Orderbook L2.
- [ ] Thiết lập quy trình Backtesting 2 bước:
  - Cài đặt `VectorBT` để quét nhanh tham số chiến lược Trend-Following / Volatility Breakout.
  - Cài đặt `NautilusTrader` để mô phỏng chính xác phí Maker/Taker, Funding Rate và độ trượt giá.
- [ ] Hoàn thiện Hard News Filter (Scraper lịch kinh tế ForexFactory lưu vào Redis).

### Phase 2: Risk Engine, State Reconciliation & Paper Trading Crypto (Tuần 4 – 5)
- [ ] Xây dựng `Risk Management Agent`: Tính toán Position Sizing theo ATR và tiêu chuẩn Kelly, thiết lập cơ chế Circuit Breaker (ngắt kết nối khi chạm ngưỡng lỗ ngày 3%).
- [ ] Xây dựng `Execution Agent` cho Crypto: Tích hợp định danh `newClientOrderId` và vòng lặp `State Reconciliation Loop` (30 giây/lần).
- [ ] Tích hợp Telegram Alert Bot: Báo cáo biến động số dư, cảnh báo rủi ro và hỗ trợ lệnh `/kill_switch`.
- [ ] Chạy Paper Trading trên Binance/Bybit Testnet 24/7 liên tục trong 14 ngày không phát sinh lỗi ngoại lệ.

### Phase 3: Khởi Chạy Live Crypto Vốn Nhỏ (Micro-Capital Live) (Tuần 6 – 7)
- [ ] Nạp vốn thực nghiệm nhỏ ($500 – $1,000) trên sàn Crypto.
- [ ] Theo dõi ma sát thực tế: So sánh độ trượt giá thực tế (Realized Slippage) so với mô phỏng backtest của NautilusTrader.
- [ ] Tích hợp Soft LLM Filter (chạy nền chu kỳ 2 tiếng/lần, kiểm tra độ ổn định của Pydantic parsing và fallback logic).
- [ ] Tinh chỉnh hệ số vào lệnh dựa trên dữ liệu vận hành thực tế.

### Phase 4: Thiết Lập Windows MT5 Execution Bridge & Pipeline Dữ Liệu Vàng (Tuần 8 – 10)
- [ ] Cài đặt Windows Server VPS, thiết lập MetaTrader 5 Terminal và kết nối tài khoản ECN/STP.
- [ ] Phát triển microservice `MT5 Bridge` (Python FastAPI + ZeroMQ Socket Server) trên Windows:
  - Stream tick Bid/Ask của XAU/USD qua ZeroMQ PUB sang Linux Core (ZeroMQ SUB).
  - Tiếp nhận và xử lý lệnh giao dịch (`OrderSend`, `OrderModify`, `OrderClose`) qua endpoint **FastAPI (REST) hoặc gRPC** có kèm timeout 3-5s & `client_order_id` (chống deadlock của ZeroMQ REQ/REP).
- [ ] Thiết lập mạng VPN nội bộ (Tailscale/WireGuard) kết nối giữa Linux VPS và Windows VPS.
- [ ] Thu thập dữ liệu Tick Bid/Ask lịch sử của XAU/USD từ Dukascopy đưa vào TimescaleDB.

### Phase 5: Backtest Khắt Khe & Paper Trading XAU/USD (Tuần 11 – 12)
- [ ] Chạy Event-Driven Backtest cho chiến lược Vàng trên `NautilusTrader` với dữ liệu Tick Bid/Ask thực tế (mô phỏng co giãn spread và phí swap).
- [ ] Kiểm chứng triệt để quy tắc chống Look-Ahead Bias đối với tín hiệu SMC và Liquidity Sweep (chỉ bắt tín hiệu khi nến đã đóng).
- [ ] Kết nối bot với tài khoản MT5 Demo thông qua Bridge, thực hiện Paper Trading trong 2 tuần liên tiếp để kiểm tra độ trễ IPC và xử lý lỗi Requote/Off-Quotes từ Broker.

### Phase 6: Triển Khai Toàn Diện Đa Tài Sản (Full Multi-Asset Production) (Tuần 13+)
- [ ] Kích hoạt Module `Correlation Guard`: Quản lý tổng mức rủi ro (Total Portfolio Heat), tự động giới hạn tỷ trọng khi cả BTC và XAU/USD cùng chịu ảnh hưởng từ cú sốc vĩ mô của đồng USD (DXY).
- [ ] Cấp vốn thực tế cho tài khoản MT5 Vàng (khởi điểm 15 - 20% quy mô dự kiến).
- [ ] Thiết lập hệ thống giám sát tự động Prometheus & Grafana theo dõi độ trễ mạng giữa Linux Core và Windows Bridge.
- [ ] Thiết lập quy trình đánh giá định kỳ hàng tuần (Weekly Risk Audit & Strategy Recalibration).
