import sys
from pathlib import Path

root_dir = Path(__file__).resolve().parent.parent
if str(root_dir) not in sys.path:
    sys.path.insert(0, str(root_dir))

import pandas as pd
from src.core.logging import logger
from src.strategies.regime_trend_strategy import RegimeTrendStrategy, RegimeStrategyParameters
from src.risk.risk_manager import RiskManager
from src.backtest.engine import EventDrivenBacktester

def run():
    csv_path = Path("data/historical/btcusdt_1h_2022_2026.csv")
    if not csv_path.exists():
        csv_path = Path("data/historical/btcusdt_1h.csv")

    if not csv_path.exists():
        logger.error(f"Không tìm thấy file dữ liệu: {csv_path}. Vui lòng chạy historical_data.py trước.")
        return

    logger.info(f"Đang nạp dữ liệu thật từ {csv_path}...")
    df = pd.read_csv(csv_path)
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    df = df.set_index("timestamp").sort_index()

    logger.info(f"Dữ liệu nạp thành công: {len(df)} nến 1H từ {df.index[0]} đến {df.index[-1]}.")

    # 1. Khởi tạo Chiến lược Định lượng Regime Trend (Option B - Donchian + Macro Daily EMA + ADX)
    params = RegimeStrategyParameters(
        model_type="OPTION_B",
        resample_timeframe="4h",
        donchian_entry_period=20,
        donchian_exit_period=10,
        use_macro_filter=True,
        macro_ema_period=200,
        regime_indicator="ADX",
        adx_period=14,
        adx_threshold=20.0,
        atr_period=14,
        atr_multiplier_sl=3.0,
        atr_multiplier_tp=8.0
    )
    strategy = RegimeTrendStrategy(params=params)

    # 2. Khởi tạo Risk Manager với Volatility-Targeted Position Sizing
    risk_manager = RiskManager(
        max_risk_per_trade=0.01,    # Rủi ro tối đa 1.0% vốn / lệnh
        daily_max_drawdown=0.03,    # Ngắt mạch 3% trong ngày
        max_concurrent_trades=1,
        atr_multiplier_sl=3.0,
        max_leverage=1.5            # Đòn bẩy danh nghĩa tối đa 1.5x
    )

    # 3. Khởi tạo Event-Driven Backtester
    backtester = EventDrivenBacktester(
        strategy=strategy,
        risk_manager=risk_manager,
        initial_capital=10000.0,
        fee_rate=0.0005,            # 0.05% Taker fee
        slippage_rate=0.0003,       # 0.03% Slippage
        default_funding_rate_8h=0.0001 # 0.01% mỗi 8 tiếng
    )

    metrics, equity_df, trades = backtester.run(df, symbol="BTCUSDT")

    # 4. Hiển thị báo cáo kết quả chi tiết
    print("\n" + "=" * 70)
    print("      BÁO CÁO HIỆU SUẤT ĐỊNH LƯỢNG ALPHA V2.0 (BTC/USDT FUTURES)")
    print("=" * 70)
    print(f" Vốn ban đầu (Initial Capital):       ${metrics.initial_capital:,.2f}")
    print(f" Vốn kết thúc (Final Equity):         ${metrics.final_equity:,.2f}")
    print(f" Lợi nhuận ròng (Net Profit):         ${metrics.net_profit:,.2f} ({metrics.total_return_pct:+.2f}%)")
    print(f" Benchmark Buy & Hold Return:         {metrics.benchmark_return_pct:+.2f}%")
    print(f" Lợi nhuận năm kép (CAGR):            {metrics.cagr_pct:.2f}%")
    print(f" Sharpe Ratio (Annualized):           {metrics.sharpe_ratio:.2f}")
    print(f" Sortino Ratio:                       {metrics.sortino_ratio:.2f}")
    print(f" Max Drawdown (Sụt giảm tối đa):      {metrics.max_drawdown_pct:.2f}%")
    print(f" Calmar Ratio:                        {metrics.calmar_ratio:.2f}")
    print("-" * 70)
    print(f" Tổng số lệnh (Total Trades):         {metrics.total_trades}")
    print(f" Lệnh thắng / Lệnh thua:              {metrics.winning_trades} / {metrics.losing_trades}")
    print(f" Tỷ lệ thắng (Win Rate):              {metrics.win_rate_pct:.2f}%")
    print(f" Hệ số lãi (Profit Factor):           {metrics.profit_factor:.2f}")
    print(f" Lợi nhuận trung bình/lệnh:           ${metrics.avg_trade_pnl:,.2f}")
    print(f" Tỷ lệ Thưởng/Rủi ro (Payoff Ratio):  {metrics.payoff_ratio:.2f}")
    print(f" Tổng phí sàn đã trả (Fees Paid):     ${metrics.total_fees_paid:,.2f}")
    print(f" Tổng Funding Rate đã trả:            ${metrics.total_funding_paid:,.2f}")
    print("=" * 70)

    # Đối soát kế toán
    sum_trade_pnl = sum(t.net_pnl for t in trades)
    print(f" Đối soát kế toán: Initial + Sum(Net PnL) = ${metrics.initial_capital + sum_trade_pnl:,.2f}")
    print(f" Chênh lệch kế toán (Discrepancy):    ${abs(metrics.final_equity - (metrics.initial_capital + sum_trade_pnl)):.6f}")
    print("=" * 70 + "\n")

if __name__ == "__main__":
    run()
