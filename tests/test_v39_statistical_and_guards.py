from datetime import datetime, timezone
import numpy as np
import pandas as pd
import pytest

from src.backtest.statistical_audit import (
    circular_block_bootstrap_mc,
    compute_deflated_sharpe_ratio,
    compute_cpcv_pbo,
    compute_wald_sprt,
    compute_kl_divergence,
)
from src.risk.microstructure_guards import (
    compute_volatility_shock_series,
    is_rollover_window,
    apply_sl_deadband,
)
from src.api.signal_radar import compute_gate_register_64bit
from src.database.sqlite_store import SQLiteStore


# =====================================================================
# 1. TEST CIRCULAR BLOCK BOOTSTRAP MONTE CARLO (5,000 TRAJECTORIES)
# =====================================================================
def test_circular_block_bootstrap_monte_carlo():
    rng = np.random.default_rng(123)
    # Chuỗi 200 lệnh có kỳ vọng dương
    pnls = list(rng.normal(loc=25.0, scale=80.0, size=200))
    res = circular_block_bootstrap_mc(pnls, initial_capital=15000.0, n_simulations=5000, block_size=10, seed=42)

    assert res["n_simulations"] == 5000
    assert res["block_size"] == 10
    assert 0.0 <= res["mc_dd_p50"] <= res["mc_dd_p95"] <= res["mc_dd_p99"]
    assert res["cvar_99_dd_pct"] >= res["mc_dd_p99"]
    assert len(res["equity_percentiles"]["p50"]) > 10


# =====================================================================
# 2. TEST DEFLATED SHARPE RATIO (DSR)
# =====================================================================
def test_deflated_sharpe_ratio():
    rng = np.random.default_rng(7)
    # Chuỗi lợi suất ngày có Sharpe cao (~4.0) trên 1000 ngày
    daily_rets = pd.Series(rng.normal(loc=0.0025, scale=0.009, size=1000))
    obs_sr = float(daily_rets.mean() / daily_rets.std() * np.sqrt(365.25))

    dsr_res = compute_deflated_sharpe_ratio(daily_rets, observed_sharpe_annual=obs_sr, n_trials=12)
    assert dsr_res["n_trials"] == 12
    assert 0.0 <= dsr_res["dsr"] <= 1.0
    assert dsr_res["dsr"] > 0.90  # Edge mạnh vượt qua hiệu chỉnh multiple testing


# =====================================================================
# 3. TEST CPCV & PROBABILITY OF BACKTEST OVERFITTING (PBO)
# =====================================================================
def test_cpcv_pbo_calculation():
    rng = np.random.default_rng(99)
    dates = pd.date_range("2022-01-01", periods=800, freq="1D", tz="UTC")
    # 3 chiến lược: S1 luôn tốt hơn S2, S3 trên toàn bộ các khối
    variants = {
        "S1_strong": pd.Series(rng.normal(0.0020, 0.008, 800), index=dates),
        "S2_med": pd.Series(rng.normal(0.0005, 0.008, 800), index=dates),
        "S3_weak": pd.Series(rng.normal(-0.0005, 0.008, 800), index=dates),
    }
    pbo_res = compute_cpcv_pbo(variants, n_blocks=16, embargo_pct=0.01)
    assert pbo_res["n_combinations"] == 12870
    assert pbo_res["pbo"] < 0.25
    assert pbo_res["passed"] is True


# =====================================================================
# 4. TEST WALD SPRT & KL-DIVERGENCE
# =====================================================================
def test_wald_sprt_and_kl_divergence():
    # Edge dương rõ rệt -> EDGE_CONFIRMED
    r_win = [1.5, 2.0, -1.0, 2.5, 1.8, -1.0, 3.0, 1.5, 2.2, 1.0, 1.8, 2.5, 1.5, 2.0, 1.5]
    sprt_pos = compute_wald_sprt(r_win, mu_target=0.25, sigma=1.25)
    assert sprt_pos["lambda_n"] >= 2.89
    assert sprt_pos["status"] == "EDGE_CONFIRMED"

    # Thua liên tục -> STOP_DRIFT_ALERT
    r_loss = [-1.0] * 15
    sprt_neg = compute_wald_sprt(r_loss, mu_target=0.25, sigma=1.25)
    assert sprt_neg["lambda_n"] <= -2.25
    assert sprt_neg["status"] == "STOP_DRIFT_ALERT"

    # KL-Divergence giữa 2 phân phối giống nhau -> STABLE
    kl_same = compute_kl_divergence(r_win * 2, r_win * 2)
    assert kl_same["kl_divergence"] < 0.05
    assert kl_same["drift_status"] == "STABLE"


# =====================================================================
# 5. TEST VOLATILITY CIRCUIT BREAKER (SCHMITT TRIGGER) & GUARDS
# =====================================================================
def test_volatility_circuit_breaker_schmitt_trigger():
    dates = pd.date_range("2025-01-01", periods=70, freq="4h", tz="UTC")
    # 55 nến bình ổn (range = 2.0)
    closes = [100.0 + (i % 2) * 0.5 for i in range(55)]
    highs = [c + 1.0 for c in closes]
    lows = [c - 1.0 for c in closes]

    # Nến 55, 56, 57: Sốc biến động cực mạnh (range = 15.0 -> ATR3/ATR50 > 2.5)
    for k in range(3):
        closes.append(closes[-1] + 8.0)
        highs.append(closes[-1] + 5.0)
        lows.append(closes[-1] - 10.0)

    # Nến 58..69: Bình ổn trở lại (range = 1.0)
    for k in range(12):
        closes.append(closes[-1] + 0.1)
        highs.append(closes[-1] + 0.5)
        lows.append(closes[-1] - 0.5)

    df = pd.DataFrame({"open": closes, "high": highs, "low": lows, "close": closes}, index=dates)
    locked_series = compute_volatility_shock_series(df)

    # Phải kích hoạt khóa ở vùng sốc (bar 57)
    assert bool(locked_series.iloc[57]) is True
    # Phải mở khóa sau khi đủ 3 nến bình ổn trở lại (bar 69)
    assert bool(locked_series.iloc[69]) is False


def test_rollover_and_sl_deadband():
    # Rollover 20:45 - 22:15 UTC
    assert is_rollover_window(datetime(2026, 1, 5, 20, 50, tzinfo=timezone.utc)) is True
    assert is_rollover_window(datetime(2026, 1, 5, 21, 30, tzinfo=timezone.utc)) is True
    assert is_rollover_window(datetime(2026, 1, 5, 22, 10, tzinfo=timezone.utc)) is True
    assert is_rollover_window(datetime(2026, 1, 5, 14, 0, tzinfo=timezone.utc)) is False

    # SL Deadband (0.1 * ATR = 1.0)
    assert apply_sl_deadband(new_sl=100.5, old_sl=100.0, atr=10.0, is_long=True) == 100.0  # < 1.0 -> giữ nguyên
    assert apply_sl_deadband(new_sl=101.2, old_sl=100.0, atr=10.0, is_long=True) == 101.2  # >= 1.0 -> cập nhật
    assert apply_sl_deadband(new_sl=99.0, old_sl=100.0, atr=10.0, is_long=True) == 100.0   # đi lùi -> giữ nguyên


# =====================================================================
# 6. TEST GATEREGISTER 64-BIT & SQLITE GATE_MASK + TELEMETRY
# =====================================================================
@pytest.mark.asyncio
async def test_gate_register_64bit_and_sqlite_telemetry(tmp_path):
    reg_ok = compute_gate_register_64bit(
        data_ready=True, session_active=True, spread_ok=True, vol_normal=True,
        margin_ok=True, dd_ok=True, auto_entry_on=True, news_clear=True,
        adx_passed=True, macro_bias="LONG", is_live_breakout=True, has_open_position=False
    )
    assert (reg_ok & 0xFF) == 0xFF        # Tất cả operational gates đều bật
    assert (reg_ok & (1 << 8)) != 0       # REGIME_TREND_PERSISTENT
    assert (reg_ok & (1 << 10)) != 0      # REGIME_HTF_BULL
    assert (reg_ok & (1 << 12)) != 0      # SIG_BREAKOUT_LONG

    # Lưu vào SQLite kèm gate_mask
    db_file = tmp_path / "test_v39.db"
    store = SQLiteStore(str(db_file))
    await store.initialize()

    now = datetime.now(timezone.utc)
    t_id = await store.record_closed_trade(
        market="GOLD", symbol="XAUUSD", side="BUY",
        entry_time=now, exit_time=now, entry_price=2600.0, exit_price=2640.0,
        size=0.05, gross_pnl=200.0, fee_or_spread=2.0, funding_or_swap=0.0,
        net_pnl=198.0, r_multiple=2.0, is_pyramid=False, exit_reason="TP",
        gate_mask=reg_ok,
    )
    assert t_id > 0

    pm = await store.get_loss_postmortem_analytics()
    assert "wald_sprt" in pm
    assert "kl_drift" in pm
    assert pm["wald_sprt"]["n_trades"] == 1
