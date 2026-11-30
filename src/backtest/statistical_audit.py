"""
Module Kiểm Định Thống Kê Chuẩn Tổ Chức (Alpha v3.9 — Statistical Audit):
1. Circular Block Bootstrap Monte Carlo (5,000 quỹ đạo, b=10)
2. Deflated Sharpe Ratio (DSR, M=12 trials)
3. Combinatorial Purged Cross-Validation (CPCV, S=16) & Probability of Backtest Overfitting (PBO)
4. Wald Sequential Probability Ratio Test (SPRT) & KL-Divergence (D_KL)
"""

import math
from itertools import combinations
from typing import Dict, List, Any, Optional, Tuple
import numpy as np
import pandas as pd


EULER_MASCHERONI = 0.5772156649015329


def _norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _norm_ppf(p: float) -> float:
    """Acklam's rational approximation for inverse standard normal CDF (accurate to 1.15e-9)."""
    if p <= 0.0:
        return -10.0
    if p >= 1.0:
        return 10.0
    a = [-3.969683028665376e+01, 2.209460984245205e+02, -2.759285104469687e+02,
         1.383577518672690e+02, -3.066479806614716e+01, 2.506628277459239e+00]
    b = [-5.447609879822406e+01, 1.615858368580409e+02, -1.556989798598866e+02,
         6.680131188771972e+01, -1.328068155288572e+01]
    c = [-7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e+00,
         -2.549732539343734e+00, 4.374664141464968e+00, 2.938163982698783e+00]
    d = [7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e+00,
         3.754408661907416e+00]
    p_low = 0.02425
    p_high = 1.0 - p_low
    if p < p_low:
        q = math.sqrt(-2.0 * math.log(p))
        return (((((c[0]*q+c[1])*q+c[2])*q+c[3])*q+c[4])*q+c[5]) / ((((d[0]*q+d[1])*q+d[2])*q+d[3])*q+1.0)
    elif p <= p_high:
        q = p - 0.5
        r = q * q
        return (((((a[0]*r+a[1])*r+a[2])*r+a[3])*r+a[4])*r+a[5])*q / (((((b[0]*r+b[1])*r+b[2])*r+b[3])*r+b[4])*r+1.0)
    else:
        q = math.sqrt(-2.0 * math.log(1.0 - p))
        return -(((((c[0]*q+c[1])*q+c[2])*q+c[3])*q+c[4])*q+c[5]) / ((((d[0]*q+d[1])*q+d[2])*q+d[3])*q+1.0)


def circular_block_bootstrap_mc(
    trade_pnls: List[float],
    initial_capital: float = 15000.0,
    n_simulations: int = 5000,
    block_size: int = 10,
    seed: int = 42,
) -> Dict[str, Any]:
    """
    Circular Block Bootstrap Monte Carlo (5,000 quỹ đạo):
    - Lấy mẫu có hoàn lại theo khối b=10 giao dịch nối vòng (giữ nguyên tương quan cụm).
    - Tính phân vị MaxDD (50%, 95%, 99%), CVaR 99% và xác suất chạm ngưỡng DD >= 15%.
    """
    n_trades = len(trade_pnls)
    if n_trades < 5:
        return {
            "n_simulations": 0,
            "mc_dd_p50": 0.0,
            "mc_dd_p95": 0.0,
            "mc_dd_p99": 0.0,
            "cvar_99_pct": 0.0,
            "prob_dd_gte_15pct": 0.0,
            "equity_percentiles": {},
        }

    rng = np.random.default_rng(seed)
    pnls = np.asarray(trade_pnls, dtype=np.float64)
    b = min(block_size, n_trades)
    n_blocks = int(np.ceil(n_trades / b))

    # Tạo ma trận chỉ số nối vòng
    start_indices = rng.integers(0, n_trades, size=(n_simulations, n_blocks))
    offsets = np.arange(b)
    # shape: (n_simulations, n_blocks * b)
    idx_matrix = (start_indices[:, :, None] + offsets[None, None, :]) % n_trades
    idx_matrix = idx_matrix.reshape(n_simulations, n_blocks * b)[:, :n_trades]

    sampled_pnls = pnls[idx_matrix]  # (n_simulations, n_trades)

    # Xây dựng đường cong vốn
    eq_paths = initial_capital + np.cumsum(sampled_pnls, axis=1)
    # Thêm cột vốn ban đầu ở t=0
    init_col = np.full((n_simulations, 1), initial_capital, dtype=np.float64)
    full_paths = np.hstack([init_col, eq_paths])

    # Tính Max Drawdown cho từng quỹ đạo
    running_max = np.maximum.accumulate(full_paths, axis=1)
    drawdowns = (running_max - full_paths) / np.maximum(running_max, 1e-9) * 100.0
    max_dds = np.max(drawdowns, axis=1)

    mc_dd_p50 = float(np.percentile(max_dds, 50))
    mc_dd_p95 = float(np.percentile(max_dds, 95))
    mc_dd_p99 = float(np.percentile(max_dds, 99))
    prob_dd_gte_15 = float(np.mean(max_dds >= 15.0) * 100.0)

    # CVaR 99% của phân phối lỗ từng lệnh (% so với vốn ban đầu) hoặc của MaxDD đuôi
    # Tính CVaR 99% của lợi suất tổng cuối kỳ (Return shortfall) và MaxDD 99%
    final_returns_pct = (full_paths[:, -1] - initial_capital) / initial_capital * 100.0
    var_1_ret = np.percentile(final_returns_pct, 1.0)
    tail_losses = final_returns_pct[final_returns_pct <= var_1_ret]
    cvar_99_ret = float(np.mean(tail_losses)) if len(tail_losses) > 0 else float(var_1_ret)

    # Tính CVaR 99% của MaxDD (kỳ vọng MaxDD trong 1% kịch bản tồi tệ nhất)
    dd_var_99 = np.percentile(max_dds, 99.0)
    tail_dds = max_dds[max_dds >= dd_var_99]
    cvar_99_dd = float(np.mean(tail_dds)) if len(tail_dds) > 0 else float(dd_var_99)

    # Lưu các dải phân vị theo trục số lệnh để vẽ fan chart (lấy mẫu ~100 điểm cho nhẹ HTML)
    step = max(1, n_trades // 100)
    sample_cols = list(range(0, n_trades + 1, step))
    if sample_cols[-1] != n_trades:
        sample_cols.append(n_trades)

    sub_paths = full_paths[:, sample_cols]
    equity_percentiles = {
        "trade_idx": sample_cols,
        "p05": [round(float(x), 2) for x in np.percentile(sub_paths, 5, axis=0)],
        "p25": [round(float(x), 2) for x in np.percentile(sub_paths, 25, axis=0)],
        "p50": [round(float(x), 2) for x in np.percentile(sub_paths, 50, axis=0)],
        "p75": [round(float(x), 2) for x in np.percentile(sub_paths, 75, axis=0)],
        "p95": [round(float(x), 2) for x in np.percentile(sub_paths, 95, axis=0)],
    }

    return {
        "n_simulations": n_simulations,
        "block_size": b,
        "mc_dd_p50": round(mc_dd_p50, 2),
        "mc_dd_p95": round(mc_dd_p95, 2),
        "mc_dd_p99": round(mc_dd_p99, 2),
        "cvar_99_dd_pct": round(cvar_99_dd, 2),
        "cvar_99_return_pct": round(cvar_99_ret, 2),
        "prob_dd_gte_15pct": round(prob_dd_gte_15, 2),
        "max_dds_sample": [round(float(x), 2) for x in max_dds[:1000]],
        "equity_percentiles": equity_percentiles,
    }


def compute_deflated_sharpe_ratio(
    daily_returns: pd.Series,
    observed_sharpe_annual: float,
    n_trials: int = 12,
    trial_sharpes_var: Optional[float] = None,
) -> Dict[str, Any]:
    """
    Tính Deflated Sharpe Ratio (DSR) theo Bailey & López de Prado (2014):
    - Hiệu chỉnh Sharpe quan sát cho M phép thử (M=12 từ v3.0 -> v3.9), độ lệch (skew) và độ nhọn (kurtosis).
    - Chuẩn đạt: DSR >= 0.95.
    """
    rets = daily_returns.dropna().values
    T = len(rets)
    if T < 30 or n_trials < 2:
        return {"dsr": 0.0, "sr_0_annual": 0.0, "passed": False, "skew": 0.0, "kurtosis": 3.0}

    # Chuyển Sharpe năm về Sharpe theo kỳ (daily)
    ann_factor = np.sqrt(365.25)
    sr_obs = observed_sharpe_annual / ann_factor

    mean_r = float(np.mean(rets))
    std_r = float(np.std(rets)) + 1e-12
    z_rets = (rets - mean_r) / std_r
    g3 = float(np.mean(z_rets ** 3))
    g4 = float(np.mean(z_rets ** 4))  # Pearson kurtosis (Normal = 3.0)

    # Nếu chưa có phương sai của M Sharpe thử nghiệm, ước lượng chuẩn từ phân phối Sharpe
    var_sr = trial_sharpes_var if (trial_sharpes_var is not None and trial_sharpes_var > 0) else (1.0 / T)

    z1 = _norm_ppf(1.0 - 1.0 / n_trials)
    z2 = _norm_ppf(1.0 - 1.0 / (n_trials * math.e))
    sr_0 = math.sqrt(var_sr) * ((1.0 - EULER_MASCHERONI) * z1 + EULER_MASCHERONI * z2)

    denom_sq = 1.0 - g3 * sr_obs + ((g4 - 1.0) / 4.0) * (sr_obs ** 2)
    denom = math.sqrt(max(denom_sq, 1e-9))

    z_dsr = ((sr_obs - sr_0) * math.sqrt(T - 1)) / denom
    dsr = float(_norm_cdf(z_dsr))

    return {
        "dsr": round(dsr, 4),
        "sr_0_annual": round(float(sr_0 * ann_factor), 2),
        "observed_sharpe": round(observed_sharpe_annual, 2),
        "n_trials": n_trials,
        "skew": round(g3, 3),
        "kurtosis": round(g4, 3),
        "passed": dsr >= 0.95,
    }


def compute_cpcv_pbo(
    strategy_daily_returns_dict: Dict[str, pd.Series],
    n_blocks: int = 16,
    embargo_pct: float = 0.01,
) -> Dict[str, Any]:
    """
    Combinatorial Purged Cross-Validation (CPCV) & Probability of Backtest Overfitting (PBO):
    - Chia chuỗi thời gian thành S=16 khối bằng nhau.
    - Đánh giá toàn bộ C(16, 8) = 12,870 tổ hợp Train/Test với Purging & Embargo.
    - Tính logit lambda_c = ln(w_c / (1 - w_c)) và PBO = P(lambda_c <= 0).
    - Chuẩn đạt: PBO < 0.25.
    """
    if not strategy_daily_returns_dict or len(strategy_daily_returns_dict) < 2:
        return {"pbo": 1.0, "n_combinations": 0, "passed": False, "logits_sample": []}

    df = pd.DataFrame(strategy_daily_returns_dict).dropna()
    n_rows, n_strats = df.shape
    if n_rows < n_blocks * 10:
        return {"pbo": 1.0, "n_combinations": 0, "passed": False, "logits_sample": []}

    # Chia thành S=16 khối
    block_indices = np.array_split(np.arange(n_rows), n_blocks)
    embargo_bars = max(1, int(n_rows * embargo_pct / n_blocks))

    # Tính trước mean và std (hoặc sum và sum_sq) trên từng khối sau khi purge/embargo
    # Ma trận returns: shape (n_rows, n_strats)
    ret_mat = df.values
    block_stats = []
    for b_idx in block_indices:
        # Purging & Embargo ở rìa khối (bỏ embargo_bars ở đầu và cuối mỗi khối khi ghép)
        if len(b_idx) > 2 * embargo_bars + 5:
            purged_idx = b_idx[embargo_bars:-embargo_bars]
        else:
            purged_idx = b_idx
        sub = ret_mat[purged_idx]
        block_stats.append((sub.mean(axis=0), sub.std(axis=0) + 1e-9, len(purged_idx)))

    block_means = np.array([s[0] for s in block_stats])  # (S, N)
    block_vars = np.array([s[1] ** 2 for s in block_stats])  # (S, N)

    half_s = n_blocks // 2
    all_combos = list(combinations(range(n_blocks), half_s))

    logits: List[float] = []
    overfit_count = 0

    for train_blocks in all_combos:
        train_set = set(train_blocks)
        test_blocks = [i for i in range(n_blocks) if i not in train_set]

        # Tính Sharpe gần đúng trên Train và Test từ các khối
        tr_mean = block_means[list(train_blocks)].mean(axis=0)
        tr_std = np.sqrt(block_vars[list(train_blocks)].mean(axis=0)) + 1e-9
        tr_sr = tr_mean / tr_std

        te_mean = block_means[test_blocks].mean(axis=0)
        te_std = np.sqrt(block_vars[test_blocks].mean(axis=0)) + 1e-9
        te_sr = te_mean / te_std

        # Chọn chiến lược tốt nhất trên Train
        best_idx = int(np.argmax(tr_sr))
        best_te_sr = te_sr[best_idx]

        # Hạng phân vị tương đối trên Test (rank / (N + 1) để tránh log(0) hoặc chia 0)
        rank = float(np.sum(te_sr <= best_te_sr))
        omega = np.clip(rank / (n_strats + 1.0), 1e-4, 1.0 - 1e-4)
        lam = float(np.log(omega / (1.0 - omega)))
        logits.append(lam)
        if lam <= 0.0:
            overfit_count += 1

    pbo = float(overfit_count / len(all_combos))
    return {
        "pbo": round(pbo, 4),
        "n_combinations": len(all_combos),
        "n_blocks": n_blocks,
        "n_variants": n_strats,
        "passed": pbo < 0.25,
        "logits_sample": [round(x, 3) for x in logits[::max(1, len(logits) // 500)]],
    }


def compute_wald_sprt(
    r_multiples: List[float],
    mu_target: float = 0.25,
    sigma: float = 1.25,
    alpha: float = 0.05,
    beta: float = 0.10,
) -> Dict[str, Any]:
    """
    Kiểm định tỷ số xác suất tuần tự Wald (SPRT):
    - H0: mu_R = 0 (không có edge)
    - H1: mu_R = mu_target > 0 (giữ đúng edge kỳ vọng)
    - A = ln((1 - beta) / alpha) ~ +2.89; B = ln(beta / (1 - alpha)) ~ -2.25
    """
    A = float(np.log((1.0 - beta) / alpha))
    B = float(np.log(beta / (1.0 - alpha)))

    if not r_multiples:
        return {
            "lambda_n": 0.0,
            "upper_bound": round(A, 2),
            "lower_bound": round(B, 2),
            "status": "OBSERVING",
            "n_trades": 0,
        }

    r_arr = np.asarray(r_multiples, dtype=np.float64)
    # Log-likelihood ratio cho phân phối chuẩn N(mu, sigma^2):
    # ln(f(r|H1)/f(r|H0)) = (mu_target * (r - mu_target / 2)) / sigma^2
    llr_steps = (mu_target * (r_arr - 0.5 * mu_target)) / (sigma ** 2)
    lambda_n = float(np.sum(llr_steps))

    if lambda_n >= A:
        status = "EDGE_CONFIRMED"
    elif lambda_n <= B:
        status = "STOP_DRIFT_ALERT"
    else:
        status = "OBSERVING"

    return {
        "lambda_n": round(lambda_n, 2),
        "upper_bound": round(A, 2),
        "lower_bound": round(B, 2),
        "status": status,
        "n_trades": len(r_multiples),
    }


def compute_kl_divergence(
    r_is: List[float],
    r_oos: List[float],
    n_bins: int = 10,
    drift_threshold: float = 0.30,
) -> Dict[str, Any]:
    """
    Tính Kullback-Leibler Divergence D_KL(P_OOS || P_IS) trên 10 bins phân phối R-multiple
    có làm trơn Laplace để phát hiện Regime/Distribution Drift.
    """
    if len(r_is) < 10 or len(r_oos) < 5:
        return {"kl_divergence": 0.0, "drift_status": "INSUFFICIENT_DATA", "is_drifted": False}

    is_arr = np.asarray(r_is, dtype=np.float64)
    oos_arr = np.asarray(r_oos, dtype=np.float64)

    # Cố định dải bin [-2.0R, +5.0R] để so sánh đồng nhất
    bin_edges = np.linspace(-2.0, 5.0, n_bins + 1)
    is_counts, _ = np.histogram(np.clip(is_arr, -2.0, 5.0), bins=bin_edges)
    oos_counts, _ = np.histogram(np.clip(oos_arr, -2.0, 5.0), bins=bin_edges)

    # Làm trơn Laplace (+1)
    p_is = (is_counts + 1.0) / (np.sum(is_counts) + n_bins)
    p_oos = (oos_counts + 1.0) / (np.sum(oos_counts) + n_bins)

    kl_val = float(np.sum(p_oos * np.log(p_oos / p_is)))

    if kl_val >= drift_threshold:
        drift_status = "HIGH_DRIFT"
    elif kl_val >= drift_threshold * 0.5:
        drift_status = "MODERATE_DRIFT"
    else:
        drift_status = "STABLE"

    return {
        "kl_divergence": round(kl_val, 4),
        "drift_threshold": drift_threshold,
        "drift_status": drift_status,
        "is_drifted": kl_val >= drift_threshold,
    }
