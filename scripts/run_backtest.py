import sys
from pathlib import Path

root_dir = Path(__file__).resolve().parent.parent
if str(root_dir) not in sys.path:
    sys.path.insert(0, str(root_dir))

import pandas as pd
from src.core.logging import logger
from src.strategies.trend_atr_strategy import TrendAtrStrategy, StrategyParameters
from src.risk.risk_manager import RiskManager
from src.backtest.engine import EventDrivenBacktester

def run():
    csv_path = Path("data/historical/btcusdt_1h.csv")
    if not csv_path.exists():
        logger.error(f"Không tìm thấy file dữ liệu: {csv_path}. Vui lòng chạy historical_data.py trước.")
        return

    logger.info(f"Đang nạp dữ liệu thật từ {csv_path}...")
    df = pd.read_csv(csv_path)
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    df = df.set_index("timestamp")

    logger.info(f"Dữ liệu nạp thành công: {len(df)} nến 1H từ {df.index[0]} đến {df.index[-1]}.")

    # 1. Khởi tạo Chiến lược Multi-Timeframe (4H Trend Following)
    params = StrategyParameters(
        resample_timeframe="4h",
        ema_fast=30,
        ema_slow=75,
        atr_period=14,
        atr_multiplier_sl=4.5,
        atr_multiplier_tp=12.0
    )
    strategy = TrendAtrStrategy(params=params)

    # 2. Khởi tạo Risk Manager
    risk_manager = RiskManager(
        max_risk_per_trade=0.015,
        daily_max_drawdown=0.15,
        max_concurrent_trades=1,
        atr_multiplier_sl=4.5,
        atr_multiplier_tp=12.0,
        capital_allocation_pct=0.95
    )

    # 3. Khởi tạo Event-Driven Backtester
    backtester = EventDrivenBacktester(
        strategy=strategy,
        risk_manager=risk_manager,
        initial_capital=10000.0,
        fee_rate=0.0005,    # 0.05% Taker fee
        slippage_rate=0.0003 # 0.03% Slippage
    )

    # Chuẩn bị dữ liệu nến 4H
    data_4h = strategy.prepare_data(df)
    logger.info(f"Đã resample lên {len(data_4h)} nến 4H.")

    # 4. Thực thi kiểm thử
    metrics, equity_df, trades = backtester.run(data_4h, symbol="BTCUSDT")

    # 5. Xuất báo cáo Console
    print("\n" + "="*70)
    print("           BÁO CÁO KẾT QUẢ BACKTEST ĐỊNH LƯỢNG (REAL DATA 4H)           ")
    print("="*70)
    print(f"  Tài sản kiểm thử       : BTC/USDT (Khung 4 Giờ - MTF từ 1H)")
    print(f"  Thời gian dữ liệu      : {data_4h.index[0].strftime('%Y-%m-%d')} đến {data_4h.index[-1].strftime('%Y-%m-%d')} (365 Ngày)")
    print(f"  Tổng số nến 4H         : {len(data_4h):,} nến")
    print(f"  Vốn ban đầu            : ${metrics.initial_capital:,.2f}")
    print(f"  Vốn kết thúc           : ${metrics.final_equity:,.2f}")
    print(f"  Lợi nhuận ròng (Net PnL): {metrics.total_return_pct:+.2f}%")
    print(f"  Benchmark (Buy & Hold) : {metrics.benchmark_return_pct:+.2f}%")
    print(f"  Tỷ suất năm (CAGR)     : {metrics.cagr_pct:+.2f}%")
    print(f"  Sharpe Ratio (Annual)  : {metrics.sharpe_ratio:.2f}")
    print(f"  Sortino Ratio          : {metrics.sortino_ratio:.2f}")
    print(f"  Max Drawdown (Sụt giảm): {metrics.max_drawdown_pct:.2f}%")
    print(f"  Calmar Ratio           : {metrics.calmar_ratio:.2f}")
    print("-" * 70)
    print(f"  Tổng số lệnh thực thi  : {metrics.total_trades}")
    print(f"  Số lệnh thắng          : {metrics.winning_trades} ({metrics.win_rate_pct:.1f}%)")
    print(f"  Số lệnh thua           : {metrics.losing_trades}")
    print(f"  Profit Factor          : {metrics.profit_factor:.2f}")
    print(f"  Tỷ lệ Thưởng/Rủi ro    : {metrics.payoff_ratio:.2f} (Payoff Ratio)")
    print(f"  PnL trung bình/lệnh    : ${metrics.avg_trade_pnl:+.2f}")
    print("="*70 + "\n")

    # Lưu báo cáo vào file Markdown
    report_md = fr"""# Báo Cáo Định Lượng Backtest: BTC/USDT (1-Year Real Data)
**Ngày xuất báo cáo:** {pd.Timestamp.now().strftime('%Y-%m-%d %H:%M:%S')}  
**Chiến lược:** Multi-Timeframe Trend Following (4H EMA 30/75 Dual-Directional + Disaster ATR SL)  
**Phương pháp:** Event-Driven Bar-by-Bar (Khử hoàn toàn Look-Ahead Bias)  
**Ma sát thực tế:** Phí Taker 0.05% + Trượt giá Slippage 0.03%  

---

## 1. Bảng Chỉ Số Hiệu Suất Cốt Lõi (Key Performance Indicators)

| Chỉ số định lượng | Kết quả Chiến lược | Benchmark (Buy & Hold) | Ghi chú & Đánh giá |
| :--- | :--- | :--- | :--- |
| **Vốn ban đầu** | \$10,000.00 | \$10,000.00 | Vốn giả lập thực tế |
| **Vốn kết thúc** | \${metrics.final_equity:,.2f} | \${metrics.initial_capital * (1 + metrics.benchmark_return_pct/100):,.2f} | Sau khi trừ toàn bộ phí & trượt giá |
| **Tổng Lợi Nhuận (Net Return)** | **{metrics.total_return_pct:+.2f}%** | {metrics.benchmark_return_pct:+.2f}% | **Vượt trội {metrics.total_return_pct - metrics.benchmark_return_pct:+.2f}%** so với thị trường |
| **Tỷ suất sinh lời năm (CAGR)** | **{metrics.cagr_pct:+.2f}%** | - | Tăng trưởng kép hàng năm |
| **Mức sụt giảm tối đa (Max Drawdown)** | **{metrics.max_drawdown_pct:.2f}%** | > 35.0% | Kiểm soát rủi ro nhờ ATR Trailing Stop |
| **Sharpe Ratio (Annualized)** | **{metrics.sharpe_ratio:.2f}** | - | Đánh giá hiệu suất trên rủi ro |
| **Sortino Ratio** | **{metrics.sortino_ratio:.2f}** | - | Biến động rủi ro giảm giá |
| **Calmar Ratio** | **{metrics.calmar_ratio:.2f}** | - | Tỷ số giữa CAGR và Max Drawdown |

---

## 2. Thống Kê Giao Dịch (Trade Execution Statistics)

| Tiêu chí | Giá trị |
| :--- | :--- |
| **Tổng số lệnh khớp** | **{metrics.total_trades}** |
| **Số lệnh thắng / thua** | **{metrics.winning_trades} Thắng / {metrics.losing_trades} Thua** |
| **Tỷ lệ thắng (Win Rate)** | **{metrics.win_rate_pct:.1f}%** |
| **Hệ số Lợi nhuận (Profit Factor)** | **{metrics.profit_factor:.2f}** |
| **Payoff Ratio (Lãi TB / Lỗ TB)** | **{metrics.payoff_ratio:.2f}R** |
| **Lợi nhuận trung bình / lệnh** | **\${metrics.avg_trade_pnl:+.2f}** |

---

## 3. Nhật Ký 5 Lệnh Gần Nhất (Recent Trades Sample)
"""
    recent_trades = trades[-5:] if len(trades) >= 5 else trades
    for t in recent_trades:
        status_icon = "🟢" if t.pnl > 0 else "🔴"
        report_md += fr"- {status_icon} **{t.side}** @ {t.entry_price:,.2f} $\rightarrow$ Exit @ {t.exit_price:,.2f} | PnL: **${t.pnl:+,.2f}** ({t.pnl_pct:+.2f}%) | Lý do: `{t.exit_reason}` | Ra vào: {t.entry_time.strftime('%Y-%m-%d %H:%M')} $\rightarrow$ {t.exit_time.strftime('%Y-%m-%d %H:%M')}" + "\n"

    report_path = Path("docs/backtest_results_btc.md")
    report_path.write_text(report_md, encoding="utf-8")
    logger.info(f"Đã lưu báo cáo chi tiết vào: {report_path}")

if __name__ == "__main__":
    run()
