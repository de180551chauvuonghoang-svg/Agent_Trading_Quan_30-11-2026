from datetime import datetime, timezone
from typing import Dict, List, Optional, Any, Tuple
import numpy as np
import pandas as pd

from src.config.settings import settings


def compute_indicators_from_buffers(
    df_4h: pd.DataFrame,
    df_1d: pd.DataFrame,
    donchian_period: int = 20,
    atr_period: int = 14,
    adx_period: int = 14,
    ema_period: int = 200,
) -> Optional[Dict[str, float]]:
    """
    Tính toán các chỉ báo lõi Alpha v3.8 từ bộ đệm nến 4H và 1D đã đóng:
    - daily_ema200_prev: EMA 200 của nến 1D đã đóng gần nhất (shift 1 ngày)
    - donchian_high_20, donchian_low_20: Đỉnh/đáy 20 nến 4H đã đóng gần nhất
    - atr_14, adx_14: ATR(14) và ADX(14) trên khung 4H
    """
    if df_4h is None or len(df_4h) < max(donchian_period, atr_period, adx_period) + 2:
        return None
    if df_1d is None or len(df_1d) < 5:
        return None

    df4 = df_4h.sort_index().copy()
    df1 = df_1d.sort_index().copy()

    # 1. Daily EMA 200 (trên nến 1D đã đóng trước đó)
    daily_ema = df1["close"].ewm(span=ema_period, adjust=False).mean()
    # Nếu nến 1D cuối cùng là ngày hôm nay (đang chạy), lấy phần tử kế cuối (shift 1)
    if len(daily_ema) >= 2:
        daily_ema_prev = float(daily_ema.iloc[-2])
    else:
        daily_ema_prev = float(daily_ema.iloc[-1])

    # 2. Donchian 20 trên 20 nến 4H đã đóng gần nhất
    recent_20 = df4.iloc[-donchian_period:]
    donchian_high_20 = float(recent_20["high"].max())
    donchian_low_20 = float(recent_20["low"].min())

    # 3. ATR(14)
    high_low = df4["high"] - df4["low"]
    high_close = (df4["high"] - df4["close"].shift(1)).abs()
    low_close = (df4["low"] - df4["close"].shift(1)).abs()
    tr = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
    atr_series = tr.rolling(window=atr_period).mean()
    atr_14 = float(atr_series.iloc[-1]) if not pd.isna(atr_series.iloc[-1]) else float(tr.mean())

    # 4. ADX(14) (Wilder smoothing)
    up_move = df4["high"] - df4["high"].shift(1)
    down_move = df4["low"].shift(1) - df4["low"]
    plus_dm = np.where((up_move > down_move) & (up_move > 0), up_move, 0.0)
    minus_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0.0)

    alpha = 1.0 / adx_period
    smooth_tr = tr.ewm(alpha=alpha, adjust=False).mean()
    smooth_plus = pd.Series(plus_dm, index=df4.index).ewm(alpha=alpha, adjust=False).mean()
    smooth_minus = pd.Series(minus_dm, index=df4.index).ewm(alpha=alpha, adjust=False).mean()

    plus_di = 100.0 * (smooth_plus / (smooth_tr + 1e-9))
    minus_di = 100.0 * (smooth_minus / (smooth_tr + 1e-9))
    dx = 100.0 * ((plus_di - minus_di).abs() / ((plus_di + minus_di).abs() + 1e-9))
    adx_series = dx.ewm(alpha=alpha, adjust=False).mean()
    adx_14 = float(adx_series.iloc[-1]) if not pd.isna(adx_series.iloc[-1]) else 0.0

    return {
        "daily_ema200_prev": daily_ema_prev,
        "donchian_high_20": donchian_high_20,
        "donchian_low_20": donchian_low_20,
        "atr_14": max(atr_14, 1e-9),
        "adx_14": adx_14,
        "last_closed_price": float(df4["close"].iloc[-1]),
    }


def compute_gate_register_64bit(
    data_ready: bool = True,
    session_active: bool = True,
    spread_ok: bool = True,
    vol_normal: bool = True,
    margin_ok: bool = True,
    dd_ok: bool = True,
    auto_entry_on: bool = True,
    news_clear: bool = True,
    adx_passed: bool = False,
    macro_bias: str = "LONG",
    is_live_breakout: bool = False,
    has_open_position: bool = False,
) -> int:
    """
    Mã hóa trạng thái cổng kiểm tra vào thanh ghi bit 64-bit (GateRegister, tài liệu 16):
    - Bits 0..7: Operational Gates (0xFF = tất cả điều kiện vận hành đạt chuẩn)
    - Bits 8..11: Regime & HTF Bias
    - Bits 12..13: Live Breakout Signal (Long/Short)
    - Bit 17: Active Position
    """
    reg = 0
    if data_ready:
        reg |= (1 << 0)
    if session_active:
        reg |= (1 << 1)
    if spread_ok:
        reg |= (1 << 2)
    if vol_normal:
        reg |= (1 << 3)
    if margin_ok:
        reg |= (1 << 4)
    if dd_ok:
        reg |= (1 << 5)
    if auto_entry_on:
        reg |= (1 << 6)
    if news_clear:
        reg |= (1 << 7)
    if adx_passed:
        reg |= (1 << 8)
    if macro_bias == "LONG":
        reg |= (1 << 10)
    else:
        reg |= (1 << 11)
    if is_live_breakout:
        reg |= (1 << 12) if macro_bias == "LONG" else (1 << 13)
    if has_open_position:
        reg |= (1 << 17)
    return reg


def evaluate_symbol_readiness(
    symbol: str,
    market: str,
    current_price: float,
    indicators: Dict[str, float],
    has_open_position: bool = False,
    auto_entry_enabled: bool = True,
    is_news_blackout: bool = False,
    crypto_open_count: int = 0,
    crypto_long_count: int = 0,
    crypto_short_count: int = 0,
    crypto_leverage: float = 0.0,
    max_concurrent_trades: int = 4,
    max_directional_positions: int = 2,
    max_portfolio_leverage: float = 3.5,
    adx_threshold: float = 20.0,
) -> Dict[str, Any]:
    """
    Tính toán đầy đủ Snapshot Readiness Score & Gate Checks cho 1 tài sản.
    """
    daily_ema200_prev = indicators["daily_ema200_prev"]
    donchian_high_20 = indicators["donchian_high_20"]
    donchian_low_20 = indicators["donchian_low_20"]
    atr_14 = indicators["atr_14"]
    adx_14 = indicators["adx_14"]

    macro_bias = "LONG" if current_price > daily_ema200_prev else "SHORT"
    ema200_passed = daily_ema200_prev > 0
    adx_passed = adx_14 >= adx_threshold

    target_trigger_price = donchian_high_20 if macro_bias == "LONG" else donchian_low_20

    if current_price > 0:
        if macro_bias == "LONG":
            raw_dist = target_trigger_price - current_price
        else:
            raw_dist = current_price - target_trigger_price
        distance_pct = (raw_dist / current_price) * 100.0
        distance_atr = raw_dist / atr_14 if atr_14 > 0 else 0.0
    else:
        raw_dist = 0.0
        distance_pct = 0.0
        distance_atr = 0.0

    is_live_breakout = bool(adx_passed and raw_dist <= 0.0)

    # Kiểm tra các chốt chặn danh mục (Gatekeeping / Risk Rules)
    can_enter = True
    block_reason: Optional[str] = None

    if has_open_position:
        can_enter = False
        block_reason = "Đã có vị thế mở"
    elif not auto_entry_enabled:
        can_enter = False
        block_reason = "Đang tắt Auto-Entry"
    elif is_news_blackout:
        can_enter = False
        block_reason = "Tin đỏ News Blackout"
    elif market == "CRYPTO":
        if crypto_open_count >= max_concurrent_trades:
            can_enter = False
            block_reason = f"Chạm trần {max_concurrent_trades} vị thế mở"
        elif macro_bias == "LONG" and crypto_long_count >= max_directional_positions:
            can_enter = False
            block_reason = f"Chạm trần {max_directional_positions} lệnh cùng chiều LONG"
        elif macro_bias == "SHORT" and crypto_short_count >= max_directional_positions:
            can_enter = False
            block_reason = f"Chạm trần {max_directional_positions} lệnh cùng chiều SHORT"
        elif crypto_leverage >= max_portfolio_leverage:
            can_enter = False
            block_reason = f"Vượt đòn bẩy {max_portfolio_leverage:.1f}x"

    # Tính Readiness Score (0 - 100) và Status
    if has_open_position:
        status = "IN_POSITION"
        readiness_score = 50.0
    elif not can_enter:
        status = "BLOCKED"
        # Tính điểm thô để tham khảo nhưng giới hạn tối đa 40 khi bị chặn
        if adx_passed:
            if distance_atr <= 0:
                raw_score = 95.0
            elif distance_atr < 0.3:
                raw_score = 88.0
            elif distance_atr <= 1.0:
                raw_score = 70.0
            else:
                raw_score = 40.0
        else:
            raw_score = 30.0
        readiness_score = min(raw_score, 40.0)
    elif is_live_breakout:
        status = "IMMINENT"
        readiness_score = min(100.0, 95.0 + min(5.0, abs(distance_atr) * 10.0))
    elif adx_passed:
        if distance_atr < 0.3:
            status = "IMMINENT"
            readiness_score = 94.0 - (distance_atr / 0.3) * 9.0
        elif distance_atr <= 1.0:
            status = "WATCHLIST"
            readiness_score = 84.0 - ((distance_atr - 0.3) / 0.7) * 24.0
        else:
            status = "WATCHLIST"
            readiness_score = max(20.0, 59.0 - (distance_atr - 1.0) * 15.0)
    else:
        status = "LOW_ADX"
        readiness_score = max(10.0, min(45.0, 45.0 - max(0.0, distance_atr) * 10.0))

    gate_mask = compute_gate_register_64bit(
        data_ready=True,
        session_active=True,
        spread_ok=True,
        vol_normal=True,
        margin_ok=(crypto_leverage < max_portfolio_leverage) if market == "CRYPTO" else True,
        dd_ok=True,
        auto_entry_on=auto_entry_enabled,
        news_clear=(not is_news_blackout),
        adx_passed=adx_passed,
        macro_bias=macro_bias,
        is_live_breakout=is_live_breakout,
        has_open_position=has_open_position,
    )

    return {
        "symbol": symbol,
        "market": market,
        "current_price": round(current_price, 4 if current_price < 100 else 2),
        "daily_ema200_prev": round(daily_ema200_prev, 4 if daily_ema200_prev < 100 else 2),
        "macro_bias": macro_bias,
        "ema200_passed": ema200_passed,
        "adx_14": round(adx_14, 1),
        "adx_passed": adx_passed,
        "atr_14": round(atr_14, 4 if atr_14 < 10 else 2),
        "donchian_high_20": round(donchian_high_20, 4 if donchian_high_20 < 100 else 2),
        "donchian_low_20": round(donchian_low_20, 4 if donchian_low_20 < 100 else 2),
        "target_trigger_price": round(target_trigger_price, 4 if target_trigger_price < 100 else 2),
        "distance_pct": round(distance_pct, 2),
        "distance_atr": round(distance_atr, 2),
        "is_live_breakout": is_live_breakout,
        "can_enter": can_enter,
        "block_reason": block_reason,
        "readiness_score": int(round(readiness_score)),
        "status": status,
        "gate_mask": gate_mask,
        "gate_mask_hex": f"0x{gate_mask:08X}",
    }


def compute_position_next_milestone(
    market: str,
    side: str,
    entry_price: float,
    initial_r: float,
    r_multiple: float,
    is_breakeven: bool,
    is_pyramided: bool,
    pyramid_level: int = 0,
    gold_max_pyramids: int = 2,
) -> Tuple[str, Optional[float]]:
    """
    Dự báo mốc quản trị vị thế tiếp theo (BE / Nhồi Tầng 1 / Nhồi Tầng 2 / Chandelier)
    cho mỗi lệnh đang mở trên Dual-Desk.
    """
    if initial_r <= 0 or entry_price <= 0:
        return ("Đang theo dõi vị thế", None)

    def _target_price(r_target: float) -> float:
        p = entry_price + r_target * initial_r if side == "BUY" else entry_price - r_target * initial_r
        return round(p, 4 if p < 100 else 2)

    # 1. Mốc +1.5R: Breakeven + Nhồi Tầng 1
    if (not is_breakeven) or (pyramid_level == 0 and not is_pyramided and r_multiple < settings.pyramid_r_threshold):
        rem_r = max(0.0, settings.pyramid_r_threshold - r_multiple)
        t_price = _target_price(settings.pyramid_r_threshold)
        return (f"Còn +{rem_r:.2f}R nữa chạm BE + Nhồi Tầng 1 (${t_price:,.2f})", t_price)

    # 2. Mốc +2.5R: Nhồi Tầng 2 cho Vàng
    if (
        market == "GOLD"
        and gold_max_pyramids >= 2
        and pyramid_level < 2
        and r_multiple < settings.gold_pyramid2_r_threshold
    ):
        rem_r = max(0.0, settings.gold_pyramid2_r_threshold - r_multiple)
        t_price = _target_price(settings.gold_pyramid2_r_threshold)
        return (f"Còn +{rem_r:.2f}R nữa Nhồi Tầng 2 (${t_price:,.2f})", t_price)

    # 3. Mốc +3.0R: Chandelier Trailing Stop
    if r_multiple < settings.chandelier_r_threshold:
        rem_r = max(0.0, settings.chandelier_r_threshold - r_multiple)
        t_price = _target_price(settings.chandelier_r_threshold)
        return (f"Còn +{rem_r:.2f}R nữa kích hoạt Chandelier (${t_price:,.2f})", t_price)

    # 4. Đã vượt +3.0R -> Đang kéo Chandelier
    return ("Đang kéo Chandelier Trailing SL", None)


class SignalRadarScanner:
    """
    Bộ quét Signal Radar tổng hợp cho toàn bộ 8 mã (7 Crypto + 1 Gold)
    và lưu trữ cache in-memory cập nhật mỗi 2-5 giây.
    """

    def __init__(self):
        self.cached_items: List[Dict[str, Any]] = []
        self.imminent_alerts: List[Dict[str, Any]] = []
        self.last_updated_at: Optional[str] = None

    def scan_all(
        self,
        crypto_buffers_4h: Dict[str, pd.DataFrame],
        crypto_buffers_1d: Dict[str, pd.DataFrame],
        crypto_prices: Dict[str, float],
        gold_buffer_4h: Optional[pd.DataFrame],
        gold_buffer_1d: Optional[pd.DataFrame],
        gold_price: Optional[float],
        open_crypto_positions: List[Dict[str, Any]],
        open_gold_positions: List[Dict[str, Any]],
        enable_crypto: bool = True,
        enable_gold: bool = True,
        is_news_blackout: bool = False,
        crypto_leverage: float = 0.0,
    ) -> Dict[str, Any]:
        items: List[Dict[str, Any]] = []

        # Đếm vị thế Crypto hiện tại
        crypto_open_syms = {p.get("symbol", "").upper() for p in open_crypto_positions}
        crypto_open_count = len(crypto_open_syms)
        crypto_long_count = sum(1 for p in open_crypto_positions if p.get("side", "").upper() == "BUY")
        crypto_short_count = sum(1 for p in open_crypto_positions if p.get("side", "").upper() == "SELL")

        # 1. Quét 7 cặp Crypto
        for sym in settings.portfolio_symbols:
            s = sym.upper()
            df_4h = crypto_buffers_4h.get(s)
            df_1d = crypto_buffers_1d.get(s)
            ind = compute_indicators_from_buffers(df_4h, df_1d)
            if not ind:
                continue

            cur_price = float(crypto_prices.get(s, ind["last_closed_price"]))
            snap = evaluate_symbol_readiness(
                symbol=s,
                market="CRYPTO",
                current_price=cur_price,
                indicators=ind,
                has_open_position=(s in crypto_open_syms),
                auto_entry_enabled=enable_crypto,
                is_news_blackout=is_news_blackout,
                crypto_open_count=crypto_open_count,
                crypto_long_count=crypto_long_count,
                crypto_short_count=crypto_short_count,
                crypto_leverage=crypto_leverage,
                max_concurrent_trades=settings.max_concurrent_trades,
                max_directional_positions=settings.max_directional_positions,
                max_portfolio_leverage=settings.max_portfolio_leverage,
            )
            items.append(snap)

        # 2. Quét Vàng XAUUSD
        gold_sym = settings.gold_symbol.upper()
        if gold_buffer_4h is not None and gold_buffer_1d is not None:
            g_ind = compute_indicators_from_buffers(gold_buffer_4h, gold_buffer_1d)
            if g_ind:
                g_cur = float(gold_price if gold_price and gold_price > 0 else g_ind["last_closed_price"])
                has_gold_pos = any(gp.get("symbol", "").upper() == gold_sym for gp in open_gold_positions)
                g_snap = evaluate_symbol_readiness(
                    symbol=gold_sym,
                    market="GOLD",
                    current_price=g_cur,
                    indicators=g_ind,
                    has_open_position=has_gold_pos,
                    auto_entry_enabled=enable_gold,
                    is_news_blackout=is_news_blackout,
                )
                items.append(g_snap)

        # Sắp xếp giảm dần theo readiness_score
        items.sort(key=lambda x: x["readiness_score"], reverse=True)

        # Lọc các cảnh báo vượt cản trực tiếp (Imminent Alerts)
        imminent_alerts = [
            it for it in items
            if it["is_live_breakout"] and it["can_enter"]
        ]

        self.cached_items = items
        self.imminent_alerts = imminent_alerts
        self.last_updated_at = datetime.now(timezone.utc).isoformat()

        return self.get_cached_payload()

    def get_cached_payload(self) -> Dict[str, Any]:
        return {
            "items": self.cached_items,
            "imminent_alerts": self.imminent_alerts,
            "updated_at": self.last_updated_at,
        }


signal_radar_scanner = SignalRadarScanner()
