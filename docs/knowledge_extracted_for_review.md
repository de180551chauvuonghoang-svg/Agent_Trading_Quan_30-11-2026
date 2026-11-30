# BÁO CÁO TRÍCH XUẤT CÔNG THỨC TOÁN HỌC & HỆ THỐNG HÓA TÀI LIỆU `tmb_quant` (`QM5H v1.0`)
**Mục đích:** Đánh giá chuyên sâu để nâng cấp chiến lược **Alpha v3.8-B** (chỉ đọc, không chỉnh sửa mã nguồn hệ thống).  
**Nguồn quét:** `external/tmb_quant/` (Tổng cộng **26 tệp Markdown** + 2 công cụ Python tham chiếu `tools/preset_codec.py`, `tools/build_knowledge.py`).

---

## 0. DANH SÁCH TOÀN BỘ TỆP ĐÃ ĐỌC

| STT | Đường dẫn tệp | Số dòng | Chủ đề chính |
| :---: | :--- | :---: | :--- |
| 1 | `README.md` | 232 | Tổng quan kiến trúc QM5H v1.0, sơ đồ luồng, cấu trúc repo |
| 2 | `01_architecture_overview.md` | 46 | Kiến trúc Semimartingale chuyển pha & bộ điều phối lai 2 động cơ |
| 3 | `02_math_winrate_vs_tail_risk.md` | 38 | Chứng minh phản chứng "100% Win" (FTAP, Doob), Gambler's Ruin, CRRA Utility |
| 4 | `03_market_regime_classifier.md` | 56 | Phân loại chế độ: fBm, Hurst ($R/S$ + DFA-1), $VR(q)$, 2-State HMM, Entropy |
| 5 | `04_glossary_and_conventions.md` | 34 | Ký hiệu toán học, chuẩn hóa tick/lot MT5, nguyên tắc Non-Repaint |
| 6 | `05_kalman_filter_state_estimation.md` | 55 | Không gian trạng thái Kalman-Bucy 2D, Riccati dạng Joseph, cổng NIS $\chi^2$ |
| 7 | `06_single_order_entry_and_sl_tp.md` | 31 | Engine A: Impulse Control Entry, Garman-Klass Volatility, SL/TP nguyên tử |
| 8 | `07_breakeven_and_trailing_dynamics.md` | 35 | Optimal Stopping 3 pha, Breakeven đệm ma sát, Ratchet Trailing & Deadband |
| 9 | `08_microstructure_session_spread_filters.md` | 33 | Vi cấu trúc: Roll's Spread, Kyle's Lambda, Amihud ILLIQ, lọc phiên/spread |
| 10 | `09_ou_mean_reversion_and_halflife.md` | 41 | Engine B: Ornstein-Uhlenbeck MLE, kiểm định Dickey-Fuller & Half-Life |
| 11 | `10_nonlinear_zscore_dca_grid.md` | 31 | Lưới Z-score phi tuyến lồi (Fokker-Planck), điều kiện đóng băng Lyapunov |
| 12 | `11_inventory_skew_tp_and_lot_sizing.md` | 44 | Dẫn xuất HJB Avellaneda-Stoikov cho Inventory-Skew Basket TP & Lot scaling |
| 13 | `12_risk_of_ruin_cvar_equity_guard.md` | 31 | EVT GPD, Rockafellar-Uryasev $\text{CVaR}_{99\%}$, bất đẳng thức Lundberg, Hard Cut |
| 14 | `13_hybrid_arbiter_state_machine.md` | 36 | Máy trạng thái hữu hạn 5 pha, phát hiện trôi phân phối $D_{\text{KL}}$, Rehydration |
| 15 | `14_fractional_kelly_vol_targeting.md` | 43 | Bài toán Merton, Quarter-Kelly ($c=0.25$), EWMA Volatility Targeting |
| 16 | `15_volatility_circuit_breaker.md` | 25 | Ngắt mạch BNS Bipower Variation Jump Test, CUSUM, Calendar & Schmitt Trigger |
| 17 | `16_bitfield_gate_register.md` | 55 | Thanh ghi Boolean 64-bit (`ulong GateRegister`) & lượng tử hóa độ tin cậy |
| 18 | `17_binary_preset_spec.md` | 51 | Đặc tả nhị phân IEEE-754 `float32` 128-byte (`.bin`) & GF(2) CRC32 |
| 19 | `18_rule_bytecode_isa.md` | 30 | Ngữ nghĩa vận hành & tập lệnh máy ảo Stack `QBC1` (`.qbc`) + CRC16-CCITT |
| 20 | `19_hex_dump_and_decoder_guide.md` | 98 | Luồng 1024-bit thô, phân rã bit IEEE-754 & vết thực thi VM |
| 21 | `20_mql5_module_architecture.md` | 32 | Kiến trúc module MQL5 `O(1)` (Ring-buffer, Welford, AR(1) trượt) |
| 22 | `21_walk_forward_monte_carlo_dsr.md` | 31 | Kiểm định chống Overfit: CPCV, PBO, Circular Block Bootstrap, DSR |
| 23 | `22_forward_test_and_vps_checklist.md` | 26 | Giám sát Forward Test bằng Wald SPRT & Checklist hạ tầng VPS |
| 24 | `23_failure_modes_and_postmortem.md` | 18 | Ma trận FMEA (FM-01 đến FM-05) & giao thức truy vết pháp y |
| 25 | `24_risk_disclaimer_and_release_notes.md` | 15 | Tuyên bố minh bạch toán học & lịch sử phát hành v1.0.0 |
| 26 | `knowledge/README.md` | 182 | Hướng dẫn sử dụng Knowledge Base (`.jsonl`, SQLite FTS5 `.db`, `.qkb`) |
| *Phụ* | `tools/` | 0 `.md` | Không có file `.md`; chứa `preset_codec.py` (613 dòng), `build_knowledge.py` (245 dòng), `decoder.html`, `requirements.txt` |

---

## CỤM A — PHÂN LOẠI TRẠNG THÁI THỊ TRƯỜNG & LỌC TÍN HIỆU
*(Tổng hợp từ `03`, `05`, `08`, `13`)*

### 1. Bộ phân loại Regime (`03_market_regime_classifier.md`)
Hệ thống kết hợp 4 bộ ước lượng đồng thuận theo chuỗi lọc $O(1)$:

1. **Hurst Exponent kép ($\hat{H}$):** Trung bình của Rescaled Range ($R/S$) và Detrended Fluctuation Analysis bậc 1 (**DFA-1**) trên thang cửa sổ $n \in \{8, 16, 32, 64\}$:
   $$F(n) = \sqrt{\frac{1}{M_n \cdot n}\sum_{\nu=1}^{M_n}\sum_{k=1}^{n}\Big(Y_{(\nu-1)n+k} - y_\nu(k)\Big)^2} \propto n^{\alpha_{\text{DFA}}}, \qquad \hat{H} = \frac{1}{2}(\hat{H}_{R/S} + \hat{\alpha}_{\text{DFA}})$$
2. **Lo–MacKinlay Heteroscedastic Variance Ratio ($VR(q)$):** Chống nhiễu GARCH clustering:
   $$VR(q) = \frac{\hat{\sigma}_c^2(q)}{\hat{\sigma}_a^2}, \qquad Z^*(q) = \frac{VR(q) - 1}{\sqrt{\hat{\theta}(q)}}$$
   Với $\hat{\theta}(q) = \sum_{j=1}^{q-1} \left[\frac{2(q-j)}{q}\right]^2 \hat{\delta}_j$ và $\hat{\delta}_j = \frac{\sum_{t=j+1}^N (r_t - \bar{r})^2 (r_{t-j} - \bar{r})^2}{\left[\sum_{t=1}^N (r_t - \bar{r})^2\right]^2}$.
3. **2-State Hidden Markov Model (HMM Forward Filter):** Vector quan sát $\mathbf{o}_t = [VR_t(q),\ |\tilde{v}_t|]^T$, phát xạ Gaussian $b_j(\mathbf{o}_t) = \mathcal{N}(\mathbf{o}_t \mid \boldsymbol{\mu}_j, \boldsymbol{\Sigma}_j)$:
   $$\tilde{\alpha}_t(j) = b_j(\mathbf{o}_t) \sum_{i \in \{0,1\}} \alpha_{t-1}(i) a_{ij}, \qquad P(S_t = j \mid \mathcal{F}_t) = \frac{\tilde{\alpha}_t(j)}{\tilde{\alpha}_t(0) + \tilde{\alpha}_t(1)}$$
4. **Cổng bất định Shannon Entropy ($H_{\text{ent}}$):**
   $$H_{\text{ent}}(S_t) = -\sum_{j \in \{0,1\}} p_{t,j} \ln p_{t,j} \in [0, \ln 2] \approx [0, 0.693]$$

- **Ngưỡng quyết định Regime:**
  - **Trending (`REGIME_TREND_PERSISTENT`, bit 8):** $\hat{H} > 0.55$, $VR(q) > 1.05$, $P(\text{Trend}) > 0.70$, và $H_{\text{ent}} < 0.61$.
  - **Mean-Reverting (`REGIME_MEAN_REVERT`, bit 9):** $\hat{H} < 0.45$, $VR(q) < 0.95$, $P(\text{MR}) > 0.70$, và $H_{\text{ent}} < 0.61$.
  - **Chaotic / Mù pha (`FLAT`):** Bất kỳ điều kiện nào không đồng thuận hoặc $H_{\text{ent}} \ge 0.61$.

### 2. Mô hình Kalman Filter 2D (`05_kalman_filter_state_estimation.md`)
- **Vector trạng thái & Ma trận hệ thống ($\Delta t = 1$ bar):**
  $$\mathbf{x}_t = \begin{bmatrix} p_t \\ v_t \end{bmatrix}, \quad \mathbf{F} = \begin{bmatrix} 1 & 1 \\ 0 & 1 \end{bmatrix}, \quad \mathbf{Q} = \begin{bmatrix} q_{\text{pos}} & 0 \\ 0 & q_{\text{vel}} \end{bmatrix}, \quad \mathbf{H} = \begin{bmatrix} 1 & 0 \end{bmatrix}, \quad \nu_t \sim \mathcal{N}(0, R)$$
- **Tham số chuẩn (`.bin`):** $q_{\text{pos}} = 0.01$, $q_{\text{vel}} = 0.001$, $R = 0.50$.
- **Cập nhật hiệp phương sai dạng Joseph (chống mất tính xác định dương SPD):**
  $$\hat{\mathbf{x}}_{t|t-1} = \mathbf{F}\hat{\mathbf{x}}_{t-1|t-1}, \qquad \mathbf{P}_{t|t-1} = \mathbf{F}\mathbf{P}_{t-1|t-1}\mathbf{F}^T + \mathbf{Q}$$
  $$e_t = y_t - \mathbf{H}\hat{\mathbf{x}}_{t|t-1}, \qquad S_t = \mathbf{H}\mathbf{P}_{t|t-1}\mathbf{H}^T + R, \qquad \mathbf{K}_t = \mathbf{P}_{t|t-1}\mathbf{H}^T S_t^{-1}$$
  $$\hat{\mathbf{x}}_{t|t} = \hat{\mathbf{x}}_{t|t-1} + \mathbf{K}_t e_t, \qquad \mathbf{P}_{t|t} = (\mathbf{I} - \mathbf{K}_t\mathbf{H})\mathbf{P}_{t|t-1}(\mathbf{I} - \mathbf{K}_t\mathbf{H})^T + \mathbf{K}_t R \mathbf{K}_t^T$$
- **Cổng ngoại lai Mahalanobis NIS $\chi^2$:**
  $$\chi^2_{\text{NIS}, t} = \frac{e_t^2}{S_t} \sim \chi^2_1$$
  Nếu $\chi^2_{\text{NIS}, t} > 10.83$ (phân vị $99.9\%$ của $\chi^2_1$), khuếch đại tạm thời $R_{\text{eff}} = R \cdot (\chi^2_{\text{NIS}, t} / 10.83)$ để lọc râu nến lỗi giá (bad tick).
- **Đặc trưng trích xuất:** Vận tốc chuẩn hóa $\tilde{v}_t = \frac{\hat{v}_{t|t}}{\sqrt{\mathbf{P}_{t|t}[1][1] + \varepsilon}}$ và $\text{SNR}_t = \frac{\hat{v}_{t|t}^2}{\mathbf{P}_{t|t}[1][1]}$.

### 3. Bộ lọc Phiên & Vi cấu trúc Spread (`08_microstructure_session_spread_filters.md`)
1. **3 Thước đo thanh khoản vi cấu trúc:**
   - **Roll's Effective Spread:** $s_{\text{eff}} = 2\sqrt{\max(0,\ -\text{Cov}(\Delta P_t, \Delta P_{t-1}))}$ (cảnh báo sổ lệnh mỏng nếu $s_{\text{eff}} \gg \text{Ask}-\text{Bid}$).
   - **Kyle's Lambda ($\lambda_{\text{Kyle}}$):** Hệ số hồi quy $\Delta P_t = \lambda_{\text{Kyle}} \cdot (\text{TickVol}_t \cdot \text{sign}(\Delta P_t)) + \varepsilon_t$.
   - **Amihud Illiquidity:** $\text{ILLIQ}_t = \frac{1}{W}\sum_{i=t-W+1}^t \frac{|r_i|}{\text{TickVol}_i + \varepsilon}$. Nếu vượt **phân vị 95 lịch sử** $\implies$ khóa Engine B (DCA).
2. **Lọc giờ phiên (`GATE_SESSION_ACTIVE`, bit 1):**
   - Mở lệnh trong khung **`13:00–23:00` UTC+7** (`06:00–16:00` UTC).
   - **Khóa cứng giờ Rollover:** **`03:45–05:15` UTC+7** (`20:45–22:15` UTC).
3. **Trần Spread động (`GATE_SPREAD_OK`, bit 2):**
   $$\text{Spread}_{\text{now}} \le \min\left(\text{max\_spread\_points},\ \alpha_{\text{sp}} \cdot \frac{\text{ATR}_{14}}{\text{Point}}\right)$$
   Với `max_spread_points = 35.0` points, $\alpha_{\text{sp}} = 0.08$ (Engine A) và $0.05$ (Engine B).
4. **Cooldown (`GATE_COOLDOWN_OK`, bit 6):** Nghỉ `cooldown_bars = 5` nến sau thoát lệnh thường, nhân **$6\times$** (`30` nến) nếu vừa dính Kill-Switch.

### 4. Máy trạng thái Hybrid Arbiter (`13_hybrid_arbiter_state_machine.md`)
- **5 Trạng thái độc quyền:** `IDLE`, `SINGLE_ACTIVE`, `DCA_ACTIVE`, `DCA_FREEZE`, `COOLDOWN`.
- **Quy tắc chuyển trạng thái:**
  - `IDLE` $\to$ `SINGLE_ACTIVE` (Engine A): Khi `G_ops == 0xFF`, `REGIME_TREND_PERSISTENT == 1`, đồng thuận HTF (`Bit 10/11`), và có tín hiệu Pullback.
  - `IDLE` $\to$ `DCA_ACTIVE` (Engine B): Khi `G_ops == 0xFF`, `REGIME_MEAN_REVERT == 1`, `OU_HALFLIFE_VALID == 1`, và $Z_t$ đạt ngưỡng.
  - `DCA_ACTIVE` $\to$ `DCA_FREEZE` (bit 19): Khi $\hat{H}_t > 0.60$, hoặc `NewsBlackout`, hoặc `JumpShock` (khóa mở thêm tầng).
  - `SINGLE_ACTIVE / DCA_ACTIVE / DCA_FREEZE` $\to$ `COOLDOWN`: Khi chạm TP, SL, Trailing, `SkewedBasketTP`, hoặc `HardEquityCut (12%)`.
- **Phát hiện trôi phân phối bằng Kullback–Leibler Divergence ($D_{\text{KL}}$):**
  Trên cửa sổ $W = 100$ nến, rời rạc hóa thành $B = 10$ bins:
  $$D_{\text{KL}}(P_{\text{live}} \parallel P_{\text{ref}}) = \sum_{i=1}^{10} P_{\text{live}}(i) \ln\left(\frac{P_{\text{live}}(i)}{P_{\text{ref}}(i)}\right)$$
  Nếu $D_{\text{KL}} > \tau_{\text{KL}}$ $\implies$ giảm hệ số Kelly xuống **50%**.

---

## CỤM B — VÀO LỆNH, THOÁT LỆNH & CHIẾN LƯỢC ĐẢO CHIỀU/LƯỚI
*(Tổng hợp từ `02`, `06`, `07`, `09`, `10`, `11`)*

### 1. Vào lệnh & SL/TP Engine A (`06_single_order_entry_and_sl_tp.md`)
- **Điều kiện vào lệnh:** `REGIME_TREND_PERSISTENT == 1` ($\hat{H} > 0.55$) + đồng thuận HTF (`EMA50 > EMA200`) + $|\tilde{v}_t| > 0.50$ ($\text{SNR}_t > 0.25$) + nhịp nén hồi $z_{\text{inn}, t} = e_t/\sqrt{S_t} \in [-1.5, -0.25]$ (Long) kèm xung tăng tốc trở lại ($z_{\text{inn}, t} > z_{\text{inn}, t-1}$ và $P_t > \text{High}_{t-1}$).
- **Garman–Klass Range Volatility** (hiệu quả gấp $7.4\times$ Close-to-Close):
  $$\hat{\sigma}_{\text{GK}, t}^2 = \frac{1}{2}\left[\ln\left(\frac{H_t}{L_t}\right)\right]^2 - (2\ln 2 - 1)\left[\ln\left(\frac{C_t}{O_t}\right)\right]^2, \qquad \hat{\sigma}_{\text{price}, t} = P_t \cdot \sqrt{\text{EMA}_{14}(\hat{\sigma}_{\text{GK}, t}^2)}$$
- **Công thức Stop Loss & Rejection:**
  $$\Delta_{\text{SL}} = \max\Big(\text{minSL},\ \text{StructDist}_8 + 0.6\cdot\text{ATR}_{14},\ 2.0\sqrt{S_t},\ 1.8\cdot\hat{\sigma}_{\text{price}, t}\Big)$$
  Từ chối lệnh nếu $\Delta_{\text{SL}} > 3.5\cdot\hat{\sigma}_{\text{price}, t}$ (tránh cú nhảy Lévy). Take Profit cố định $\Delta_{\text{TP}} = 3.0 \cdot \Delta_{\text{SL}}$.

### 2. Breakeven & Trailing Dynamics (`07`) vs. Alpha v3.8-B
| Tiêu chí | `QM5H` (`07_breakeven_and_trailing_dynamics`) | **Alpha v3.8-B (Hiện tại)** |
| :--- | :--- | :--- |
| **Kích hoạt Breakeven** | **$M_t \ge +1.2R$** (`single_be_trigger_r = 1.2`) | **`+1.5R`** (`pyramid_r_threshold = 1.5`) |
| **Mức khóa lãi BE** | **$+0.1R$** (`P_entry + dir * 0.1 * SL_0`) | Breakeven + bù phí/spread thực tế |
| **Kích hoạt Trailing** | **$M_t \ge +2.0R$** | **`+3.0R`** (`chandelier_r_threshold = 3.0`) |
| **Công thức Trailing** | $\max(P_{\text{SL},t-1},\ \text{High}_{[t-5..t]} - k_{\text{ch}}\max(\text{ATR}_{14}, \hat{\sigma}_{\text{price}}),\ \hat{p}_t - 0.5\text{ATR}_{14})$ | **Chandelier 2.0x ATR** từ đỉnh/đáy cao nhất |
| **Nhồi lệnh (Pyramiding)** | Không nhồi trong Engine A (chỉ đơn lệnh) | Nhồi **2 tầng Vàng** (+1.5R 50%, +2.5R 25%) & **1 tầng Crypto** (+1.5R 50%) |
| **Chống spam lệnh sửa SL** | Deadband $\delta_{\min} = \max(0.1\cdot\text{ATR}_{14},\ 2\cdot\text{StopsLevel})$ | Cập nhật theo bước giá & đóng nến / tick |

### 3. Ornstein-Uhlenbeck (`09`), Z-Score Grid (`10`) & Inventory Skew (`11`) + Tail Risk (`02`)
- **Mô hình OU (cửa sổ $M = 120$ nến):** $X_t = P_t - \hat{p}_t$, hồi quy AR(1) $X_t = \alpha + b X_{t-1} + \eta_t$:
  $$\hat{\theta} = -\ln(\hat{b}), \qquad \hat{\mu} = \frac{\hat{\alpha}}{1 - \hat{b}}, \qquad t_{1/2} = \frac{\ln(2)}{\hat{\theta}}$$
  - **Cổng dừng (`OU_HALFLIFE_VALID`, bit 14):** Phải thỏa đồng thời $t_{\text{DF}} < -2.58$ và $t_{1/2} \in [4.0,\ 48.0]$ nến.
- **Lưới Z-Score phi tuyến (`10`):** Tối đa $K = 5$ tầng, `dca_z_entry = 1.75`, `dca_z_step = 0.75`:
  $$Z_{\text{req}}(k) = 1.75 + 0.75 \cdot k^{1.15} \implies \{1.75,\ 2.50,\ 3.41,\ 4.40,\ 5.44\}$$
  Khoảng cách tối thiểu giữa các tầng tăng dần từ $\max(0.75\sigma, 0.8\text{ATR})$ ở $k=1$ đến $\max(1.04\sigma, 1.5\text{ATR})$ ở $k=4$. Nếu $\hat{H} > 0.60$, bật `ARB_RECOVERY_FREEZE` (khóa mở thêm tầng).
- **Inventory Skew TP (`11`):**
  $$\Delta_{\text{TP}}(n) = \Delta_{\text{TP}, 0} \cdot \exp\big(-0.18(n - 1)\big), \qquad P_{\text{TP, basket}}(n) = \bar{P}_n + \Delta_{\text{TP}}(n)$$
  Khi mở tới tầng $n=5$, mục tiêu chốt rổ thu hẹp còn $48.7\%$ ($\exp(-0.72)$) để thoát rổ nhanh nhất. Lot tăng theo cấp số nhân bị chặn `dca_lot_mult = 1.35` (tổng 5 tầng tối đa $\approx 9.956\,q_{\text{base}}$).
- **Giới hạn rủi ro đuôi (`02`):** Chứng minh theo **FTAP & Doob's Optional Stopping** rằng DCA không SL chỉ nén xác suất thua vào đuôi trái ($\mu_3 \ll 0, \mu_4 \gg 3$) chứ không tạo Alpha; do đó bắt buộc phải cắt cụt đuôi bằng `HardEquityCut (12%)`.

---

## CỤM C — QUẢN TRỊ RỦI RO, SIZING & NGẮT MẠCH
*(Tổng hợp từ `12`, `14`, `15`)*

### 1. Fractional Kelly & EWMA Volatility Targeting (`14`) vs. Fixed Risk của Alpha v3.8-B
- **Công thức `QM5H`:**
  - Dùng **Quarter-Kelly ($c = 0.25$)** trên $f^* = \frac{\mu - r_f}{\sigma^2}$, giữ được **$43.75\%$ tăng trưởng kỳ vọng** nhưng giảm tới **$93.75\%$ phương sai** và giảm xác suất sụt giảm $50\%$ xuống $0.5^7 \approx 0.78\%$.
  - Kết hợp **EWMA Volatility ($\lambda = 0.94$)** và mục tiêu biến động năm `target_ann_vol = 0.15` (15%):
    $$\sigma_{\text{bar}, t}^2 = 0.94 \sigma_{\text{bar}, t-1}^2 + 0.06 r_{t-1}^2, \qquad w_{\text{vol}, t} = \text{clamp}\left(\frac{0.15}{\sigma_{\text{ann}, t}},\ 0.35,\ 1.50\right)$$
    $$q_A = \text{NormalizeLot}\left(\frac{E_t \cdot \min\big(f_{\text{used}} w_{\text{vol}, t},\ \text{RiskCap}_A\big)}{(\Delta_{\text{SL}}/\text{tickSize}) \cdot \text{tickValue}}\right)$$
- **So sánh với Alpha v3.8-B:** Alpha v3.8-B dùng Fixed Fractional Risk (`0.90%` Crypto / `1.20%` Gold) chia cho `3.0x ATR` (vốn đã chuẩn hóa theo biến động ATR tức thời), đơn giản hơn nhưng chưa có lớp điều tiết `w_vol` theo biến động năm mục tiêu `15%` và chưa có hệ số giảm tốc `0.5x` khi phát hiện drift $D_{\text{KL}}$.

### 2. CVaR Equity Guard (`12`) & Volatility Circuit Breaker (`15`)
1. **CVaR & Hard Equity Cut (`12`):**
   - Đo lường đuôi dày bằng **EVT GPD** và **Rockafellar–Uryasev $\text{CVaR}_{99\%}$**.
   - **Hard Equity Cut:** Ngưỡng cắt lỗ cứng **`12.0%`** (`hard_equity_cut_pct = 12.0`). Kiểm tra tổng rủi ro cả rổ $K_{\text{eff}}$ tầng $\le 0.12 E_t$, và yêu cầu **`MarginLevel_proj >= 500%`** (`GATE_MARGIN_OK`).
2. **Volatility Circuit Breaker (`15`):**
   - **BNS Bipower Variation Jump Test:**
     $$RV_t = \sum r_i^2, \qquad BV_t = \frac{\pi}{2}\sum |r_i|\,|r_{i-1}|, \qquad \hat{J}_t = \max\left(0,\ \frac{RV_t - BV_t}{RV_t}\right)$$
   - **CUSUM một phía ($k_{\text{ref}} = 1.25$):** $S_t^+ = \max(0,\ S_{t-1}^+ + |r_t|/\sigma_{\text{EWMA}, t-1} - 1.25)$.
   - **Ngưỡng kích hoạt ngắt mạch (Schmitt Trigger):**
     - **Ngắt ngay (`GATE_VOL_NORMAL = 0`):** Khi $\hat{J}_t > 0.35$ (trên 35% phương sai là cú nhảy), hoặc $|r_t| > 4\sigma_{\text{EWMA}}$, hoặc $S_t^+ > 5.0$, hoặc $\rho_{\text{vol}} = \text{ATR}_3 / \text{ATR}_{50} > 2.5$.
     - **Mở lại (Hysteresis):** Chỉ mở lại khi $\rho_{\text{vol}} < 1.6$ và $S_t^+ < 1.5$ duy trì **3 nến đóng cửa liên tiếp** + `Spread OK`.
   - **News Filter (`GATE_NEWS_CLEAR`):** Chặn **$\pm 30$ phút** quanh tin `HIGH` của USD/EUR/GBP.

---

## CỤM D — KIẾN TRÚC THỰC THI, BYTECODE & KIỂM ĐỊNH THỐNG KÊ
*(Tổng hợp từ `01`, `04`, `16`–`21`, `22`, `23`, `knowledge/`, `tools/`)*

### 1. Hạ tầng Thực thi & Khả năng áp dụng cho Python–MT5 (`16`–`20`)
- **`GateRegister` 64-bit (`16`):** Gom toàn bộ 36+ điều kiện trạng thái (Operational Gates `0..7`, Regime `8..11`, Signals `12..16`, Arbiter `17..19`, DCA count `20..23`, Quant Confidence `24..31`, Exec Flags `32..35`) vào một số `uint64`. Kiểm tra điều kiện chỉ bằng 2 phép bit (`(reg & req) == req`).
  - *Áp dụng cho Alpha v3.8-B:* Rất hữu ích để nâng cấp **Signal Radar** & **SQLite `system_events`** — chỉ cần lưu 1 số nguyên `gate_mask` cho mỗi nến/lệnh để truy vết pháp y chính xác lý do vào/chặn lệnh.
- **Binary Preset `.bin` (`128B` + `CRC32`) & Bytecode VM `QBC1` (`17`, `18`, `19`):** Cho phép tách rời tham số & luật quyết định khỏi code EA MQL5, đảm bảo dừng tất định (DAG) trong vòng lặp `OnNewBar()`. (Ít cấp thiết cho Python thuần vì Python có thể cấu hình qua Pydantic `settings.py`, nhưng rất hay nếu sau này triển khai EA thuần trên MT5).
- **Thuật toán $O(1)$ (`20`) & Rehydration (`13`):** Lưu ý thuật toán **Welford running variance** và **Position Rehydration** từ `magic_number` + `comment` (hệ thống Alpha v3.8-B của chúng ta đã triển khai tương đương qua `MT5StateReconciler` và `_PYR1/_PYR2`).

### 2. Quy chuẩn Kiểm định Thống kê (`21_walk_forward_monte_carlo_dsr.md` & `22`)
Bộ tiêu chuẩn kiểm định 4 lớp chống Overfit cực kỳ giá trị để nâng cấp script backtest của Alpha v3.8-B:
1. **CPCV & Probability of Backtest Overfitting ($\text{PBO}$):**
   - Chia chuỗi thời gian thành $S = 16$ khối, tạo $\binom{16}{8}$ tổ hợp Train/Test có **Purging** & **Embargo**.
   - Tính $\lambda_c = \ln\left(\frac{\bar{\omega}_c}{1 - \bar{\omega}_c}\right)$ và **$\text{PBO} = P(\lambda_c \le 0) < 0.25$**.
2. **Circular Block Bootstrap (5,000 quỹ đạo Monte Carlo):**
   - Lấy mẫu có hoàn lại theo khối $b = 10$ giao dịch liên tiếp (giữ nguyên tương quan cụm lỗ/lãi), đo phân vị $\text{MaxDD}_{95\%}$, $\text{MaxDD}_{99\%}$ và $\text{CVaR}_{99\%}$.
3. **Deflated Sharpe Ratio ($\text{DSR} \ge 0.95$):**
   - Hiệu chỉnh Sharpe quan sát $\widehat{\text{SR}}$ theo số lượng phép thử $M$, độ lệch $\hat{\gamma}_3$ và độ nhọn $\hat{\gamma}_4$:
     $$\text{SR}_0 = \sqrt{\text{Var}[\{\text{SR}_m\}]} \left[(1 - \gamma_{\text{EM}})\,\Phi^{-1}\left(1 - \frac{1}{M}\right) + \gamma_{\text{EM}}\,\Phi^{-1}\left(1 - \frac{1}{M e}\right)\right]$$
     $$\text{DSR} = \Phi\left(\frac{(\widehat{\text{SR}} - \text{SR}_0)\sqrt{T - 1}}{\sqrt{1 - \hat{\gamma}_3 \widehat{\text{SR}} + \frac{\hat{\gamma}_4 - 1}{4}\widehat{\text{SR}}^2}}\right) \ge 0.95$$
4. **Giám sát Forward Test bằng Wald SPRT (`22`):**
   - Tính tích lũy $\Lambda_n = \sum_{i=1}^n \ln\frac{f(R_i \mid H_1)}{f(R_i \mid H_0)}$ với $\alpha = 0.05, \beta = 0.10 \implies A \approx +2.89, B \approx -2.25$. Chạm $-2.25$ thì dừng bot ngay để kiểm tra trôi phân phối.

---

## ĐỀ XUẤT ỨNG DỤNG THỰC TIỄN CHO ALPHA v3.8-B (ĐỂ ĐÁNH GIÁ)
1. **Nên lấy ngay (High ROI, không phá vỡ lõi Trend 4H):**
   - **Kiểm định `DSR`, `PBO` & `Circular Block Bootstrap` (5,000 paths)** vào bộ audit để chứng minh Alpha v3.8-B (`Max DD 8.69%`, `Sharpe 1.21`) không bị overfit.
   - **Volatility Circuit Breaker ($\rho_{\text{vol}} = \text{ATR}_3/\text{ATR}_{50} > 2.5$ hoặc BNS Jump $\hat{J}_t > 0.35$)** + **Roll's Effective Spread** để chặn vào lệnh Crypto/Vàng khi thị trường vừa trải qua flash-crash/cú nhảy thanh khoản rỗng.
   - **Wald SPRT & $D_{\text{KL}}$ Drift Monitor** trên Tab Analytics / Signal Radar để cảnh báo sớm khi hiệu suất Live bắt đầu lệch khỏi phân phối Backtest.
2. **Không nên áp dụng (Rủi ro cao hơn lợi ích với hệ thống hiện tại):**
   - **Engine B (Z-Score DCA Grid):** Gây rủi ro đuôi cực lớn trên Vàng (`XAUUSD`) và Altcoin khi gặp xu hướng một chiều (đã được chứng minh qua việc loại bỏ Mean-Reversion v4.0 trước đó).
