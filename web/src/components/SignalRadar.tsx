import React, { useState } from 'react';
import {
  ChevronDown,
  ChevronUp,
  Radar,
  Zap,
  CheckCircle2,
  XCircle,
  AlertCircle,
  Clock
} from 'lucide-react';

export interface SignalRadarItem {
  symbol: string;
  market: 'CRYPTO' | 'GOLD';
  current_price: number;
  daily_ema200_prev: number;
  macro_bias: 'LONG' | 'SHORT';
  ema200_passed: boolean;
  adx_14: number;
  adx_passed: boolean;
  atr_14: number;
  donchian_high_20: number;
  donchian_low_20: number;
  target_trigger_price: number;
  distance_pct: number;
  distance_atr: number;
  is_live_breakout: boolean;
  can_enter: boolean;
  block_reason?: string | null;
  readiness_score: number;
  status: 'IMMINENT' | 'WATCHLIST' | 'LOW_ADX' | 'IN_POSITION' | 'BLOCKED';
  gate_mask?: number;
  gate_mask_hex?: string;
}

export interface SignalRadarData {
  items: SignalRadarItem[];
  imminent_alerts: SignalRadarItem[];
  updated_at?: string | null;
}

interface SignalRadarProps {
  data: SignalRadarData | null;
  countdownSec: number;
}

function formatCountdownMMSS(sec: number): string {
  const safe = Math.max(0, Math.floor(sec));
  const m = Math.floor((safe % 3600) / 60);
  const h = Math.floor(safe / 3600);
  const s = safe % 60;
  if (h > 0) {
    return `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
  }
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
}

function formatPrice(p: number): string {
  if (p >= 1000) return `$${p.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  if (p >= 10) return `$${p.toFixed(2)}`;
  return `$${p.toFixed(4)}`;
}

export const SignalRadar: React.FC<SignalRadarProps> = ({ data, countdownSec }) => {
  const [collapsed, setCollapsed] = useState(false);

  const items = data?.items ?? [];
  const imminentAlerts = data?.imminent_alerts ?? [];
  const countdownText = formatCountdownMMSS(countdownSec);

  const getStatusBadge = (status: SignalRadarItem['status']) => {
    switch (status) {
      case 'IMMINENT':
        return {
          label: '🔥 SÁT ĐIỂM NỔ',
          badgeClass: 'bg-emerald-500/20 text-emerald-300 border-emerald-500/40',
          barClass: 'bg-emerald-500',
        };
      case 'WATCHLIST':
        return {
          label: '⚡ THEO DÕI',
          badgeClass: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
          barClass: 'bg-amber-400',
        };
      case 'LOW_ADX':
        return {
          label: '⏳ CHỜ ADX >= 20',
          badgeClass: 'bg-slate-700/40 text-slate-300 border-slate-600/50',
          barClass: 'bg-slate-500',
        };
      case 'IN_POSITION':
        return {
          label: '📌 ĐANG GIỮ LỆNH',
          badgeClass: 'bg-blue-500/20 text-blue-300 border-blue-500/40',
          barClass: 'bg-blue-400',
        };
      case 'BLOCKED':
        return {
          label: '⛔ BỊ CHẶN',
          badgeClass: 'bg-red-500/20 text-red-300 border-red-500/40',
          barClass: 'bg-red-500',
        };
    }
  };

  return (
    <div className="bg-[#131822] border border-[#1E2636] rounded-xl overflow-hidden">
      {/* Header Bar */}
      <div className="px-5 py-3 bg-[#171D2A] border-b border-[#1E2636] flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2.5">
          <Radar className="w-4 h-4 text-emerald-400 animate-pulse" />
          <h3 className="font-bold text-sm tracking-wide text-white">
            SIGNAL RADAR & DỰ BÁO TÍN HIỆU 4H
          </h3>
          <span className="text-[10px] px-2 py-0.5 rounded bg-[#1E2636] text-slate-300 font-mono">
            {items.length} MÃ ĐANG QUÉT
          </span>
          {imminentAlerts.length > 0 && (
            <span className="text-[10px] px-2 py-0.5 rounded bg-emerald-500/20 text-emerald-300 border border-emerald-500/40 font-mono font-bold">
              {imminentAlerts.length} VƯỢT CẢN TRỰC TIẾP
            </span>
          )}
        </div>

        <div className="flex items-center gap-3">
          <div className="flex items-center gap-1.5 text-xs font-mono text-slate-400">
            <Clock className="w-3.5 h-3.5 text-blue-400" />
            <span>Đóng nến 4H sau:</span>
            <span className="text-white font-bold">{countdownText}</span>
          </div>
          <button
            onClick={() => setCollapsed(!collapsed)}
            className="flex items-center gap-1 text-xs px-2.5 py-1 rounded bg-[#1E2636] hover:bg-[#273147] text-slate-300 transition"
          >
            <span>{collapsed ? 'Mở rộng' : 'Thu gọn'}</span>
            {collapsed ? <ChevronDown className="w-3.5 h-3.5" /> : <ChevronUp className="w-3.5 h-3.5" />}
          </button>
        </div>
      </div>

      {/* Live Breakout Alert Banner */}
      {imminentAlerts.length > 0 && (
        <div className="mx-4 mt-4 p-3.5 rounded-lg border border-emerald-500/60 bg-emerald-500/10 shadow-[0_0_20px_rgba(16,185,129,0.18)] flex items-start gap-3">
          <Zap className="w-5 h-5 text-emerald-400 shrink-0 mt-0.5 animate-bounce" />
          <div className="text-xs leading-relaxed text-emerald-100">
            <span className="font-bold text-emerald-300">
              ⚡ SẮP KHỚP LỆNH KHI ĐÓNG NẾN 4H (còn {countdownText}):{' '}
            </span>
            <span className="font-mono font-semibold text-white">
              {imminentAlerts
                .map((a) => `[${a.symbol} ${a.macro_bias} @ ${formatPrice(a.current_price)}]`)
                .join(', ')}
            </span>{' '}
            <span>
              đang vượt cản Donchian 20 — Nếu giữ vững vùng giá này đến lúc đóng nến, bot sẽ tự động vào lệnh!
            </span>
          </div>
        </div>
      )}

      {/* 8-Asset Radar Grid */}
      {!collapsed && (
        <div className="p-4">
          {items.length === 0 ? (
            <div className="py-8 text-center text-xs text-slate-500">
              Đang chờ dữ liệu warm-up nến 4H / 1D từ Binance & MT5 để hiển thị Signal Radar...
            </div>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-4 gap-3.5">
              {items.map((item) => {
                const st = getStatusBadge(item.status);
                const isBreakout = item.distance_pct <= 0;
                const isNearBreakout = !isBreakout && item.distance_pct < 0.5;

                return (
                  <div
                    key={item.symbol}
                    className={`bg-[#0E131C] border rounded-lg p-3.5 flex flex-col justify-between transition ${
                      item.is_live_breakout && item.can_enter
                        ? 'border-emerald-500/60 shadow-[0_0_12px_rgba(16,185,129,0.15)]'
                        : 'border-[#1E2636] hover:border-[#2C374F]'
                    }`}
                  >
                    {/* Top Row: Symbol + Market + Bias */}
                    <div>
                      <div className="flex items-center justify-between gap-2">
                        <div className="flex items-center gap-1.5">
                          <span className="font-bold font-mono text-sm text-white">{item.symbol}</span>
                          <span
                            className={`text-[9px] px-1.5 py-0.5 rounded font-mono font-semibold ${
                              item.market === 'GOLD'
                                ? 'bg-amber-500/15 text-amber-300'
                                : 'bg-blue-500/15 text-blue-300'
                            }`}
                          >
                            {item.market}
                          </span>
                          {item.gate_mask_hex && (
                            <span
                              title={`64-bit GateRegister: ${item.gate_mask_hex}`}
                              className="text-[9px] px-1 py-0.5 rounded bg-[#171E2C] text-slate-400 font-mono"
                            >
                              {item.gate_mask_hex}
                            </span>
                          )}
                        </div>
                        <span
                          className={`text-[10px] px-2 py-0.5 rounded font-bold font-mono ${
                            item.macro_bias === 'LONG'
                              ? 'bg-emerald-500/15 text-emerald-400'
                              : 'bg-red-500/15 text-red-400'
                          }`}
                        >
                          {item.macro_bias}
                        </span>
                      </div>

                      {/* Readiness Score Bar + Status Badge */}
                      <div className="mt-2.5">
                        <div className="flex items-center justify-between text-[10px] mb-1">
                          <span className={`px-1.5 py-0.5 rounded border font-semibold ${st.badgeClass}`}>
                            {st.label}
                          </span>
                          <span className="font-mono font-bold text-slate-200">
                            {item.readiness_score}%
                          </span>
                        </div>
                        <div className="w-full h-1.5 bg-[#1A2232] rounded-full overflow-hidden">
                          <div
                            className={`h-full rounded-full transition-all duration-300 ${st.barClass}`}
                            style={{ width: `${Math.min(100, Math.max(0, item.readiness_score))}%` }}
                          />
                        </div>
                      </div>

                      {/* Current Price vs Trigger Price */}
                      <div className="mt-2.5 pt-2 border-t border-[#192130] space-y-1 text-[11px] font-mono">
                        <div className="flex items-center justify-between">
                          <span className="text-slate-400">Giá hiện tại:</span>
                          <span className="text-white font-semibold">{formatPrice(item.current_price)}</span>
                        </div>
                        <div className="flex items-center justify-between">
                          <span className="text-slate-400">Giá kích hoạt:</span>
                          <span className="text-blue-300 font-semibold">{formatPrice(item.target_trigger_price)}</span>
                        </div>
                        <div className="flex items-center justify-between text-[10px]">
                          <span className="text-slate-500">Khoảng cách:</span>
                          {isBreakout ? (
                            <span className="text-emerald-400 font-bold">
                              ĐÃ VƯỢT CẢN +{Math.abs(item.distance_pct).toFixed(2)}%
                            </span>
                          ) : (
                            <span className={isNearBreakout ? 'text-amber-300 font-semibold' : 'text-slate-300'}>
                              cách +{item.distance_pct.toFixed(2)}% / {item.distance_atr.toFixed(2)} ATR
                            </span>
                          )}
                        </div>
                      </div>
                    </div>

                    {/* 4 Condition Pills */}
                    <div className="mt-3 pt-2 border-t border-[#192130] flex flex-wrap gap-1.5 text-[10px] font-mono">
                      {/* 1. EMA200 */}
                      <span
                        className={`inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded ${
                          item.ema200_passed
                            ? 'bg-emerald-500/15 text-emerald-300'
                            : 'bg-slate-800 text-slate-400'
                        }`}
                      >
                        {item.ema200_passed ? <CheckCircle2 className="w-2.5 h-2.5" /> : <XCircle className="w-2.5 h-2.5" />}
                        EMA200
                      </span>

                      {/* 2. ADX */}
                      <span
                        className={`inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded ${
                          item.adx_passed
                            ? 'bg-emerald-500/15 text-emerald-300'
                            : 'bg-amber-500/15 text-amber-300'
                        }`}
                      >
                        {item.adx_passed ? <CheckCircle2 className="w-2.5 h-2.5" /> : <XCircle className="w-2.5 h-2.5" />}
                        ADX:{item.adx_14.toFixed(1)}
                      </span>

                      {/* 3. Donchian 20 */}
                      <span
                        className={`inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded ${
                          isBreakout
                            ? 'bg-emerald-500/15 text-emerald-300'
                            : isNearBreakout
                            ? 'bg-orange-500/15 text-orange-300'
                            : 'bg-slate-800 text-slate-400'
                        }`}
                      >
                        {isBreakout ? <CheckCircle2 className="w-2.5 h-2.5" /> : <AlertCircle className="w-2.5 h-2.5" />}
                        Donchian20
                      </span>

                      {/* 4. Slot / Risk */}
                      <span
                        title={item.block_reason || 'Sẵn sàng mở vị thế'}
                        className={`inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded ${
                          item.can_enter
                            ? 'bg-emerald-500/15 text-emerald-300'
                            : 'bg-red-500/15 text-red-300 cursor-help'
                        }`}
                      >
                        {item.can_enter ? <CheckCircle2 className="w-2.5 h-2.5" /> : <XCircle className="w-2.5 h-2.5" />}
                        {item.can_enter ? 'Slot/Risk' : item.block_reason || 'Blocked'}
                      </span>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}
    </div>
  );
};
