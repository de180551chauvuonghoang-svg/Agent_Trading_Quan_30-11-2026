import React, { useState, useEffect, useRef } from 'react';
import {
  Activity,
  AlertTriangle,
  ArrowDownRight,
  ArrowUpRight,
  BookOpen,
  CheckCircle2,
  Clock,
  Download,
  FileText,
  Layers,
  Lightbulb,
  Lock,
  OctagonAlert,
  Power,
  RefreshCw,
  Scale,
  Search,
  Shield,
  ShieldAlert,
  Sliders,
  TrendingDown,
  TrendingUp,
  Wallet,
  Zap,
  X
} from 'lucide-react';
import {
  AreaChart,
  Area,
  BarChart,
  Bar,
  XAxis,
  YAxis,
  Tooltip,
  ResponsiveContainer,
  CartesianGrid,
  Cell
} from 'recharts';
import { SignalRadar, SignalRadarData } from './components/SignalRadar';

interface OverviewData {
  timestamp: string;
  total_equity: number;
  total_unrealized_pnl: number;
  crypto: {
    equity: number;
    available_balance: number;
    unrealized_pnl: number;
    leverage: number;
    max_leverage: number;
    daily_drawdown_pct: number;
    max_daily_drawdown_pct: number;
    connected: boolean;
    auto_entry: boolean;
  };
  gold: {
    balance: number;
    equity: number;
    free_margin: number;
    unrealized_pnl: number;
    connected: boolean;
    auto_entry: boolean;
  };
  news: {
    is_blackout: boolean;
    upcoming_events: Array<{
      title: string;
      country: string;
      date_str: string;
      impact: string;
      time_utc: string;
    }>;
  };
  next_bar_countdown_sec: number;
  performance: {
    total_trades: number;
    win_rate: number;
    total_net_pnl: number;
    profit_factor: number;
    pyramid_trades: number;
  };
}

interface PositionItem {
  market: string;
  symbol: string;
  side: string;
  size: number;
  entry_price: number;
  mark_price: number;
  unrealized_pnl: number;
  stop_loss: number;
  r_multiple: number;
  is_breakeven: boolean;
  is_pyramided: boolean;
  pyramid_level?: number;
  chandelier_active: boolean;
  next_milestone_label?: string;
  next_milestone_price?: number | null;
  ticket?: number | null;
}

interface ClosedTradeItem {
  id: number;
  market: string;
  symbol: string;
  side: string;
  entry_time: string;
  exit_time: string;
  entry_price: number;
  exit_price: number;
  size: number;
  gross_pnl: number;
  fee_or_spread: number;
  funding_or_swap: number;
  net_pnl: number;
  r_multiple: number;
  is_pyramid: number;
  pyramid_level?: number;
  adx_at_entry?: number | null;
  holding_bars?: number | null;
  mfe_r?: number | null;
  mae_r?: number | null;
  loss_category?: string | null;
  lesson_note?: string | null;
  exit_reason: string;
}

interface LossPostMortemData {
  total_losing_trades: number;
  total_loss_amount: number;
  avg_loss_amount: number;
  avg_holding_bars: number;
  mfe_gte_1r_pct: number;
  pyramid_loss_pct: number;
  category_breakdown: Array<{
    category: string;
    count: number;
    pct: number;
    total_loss: number;
  }>;
  top_losing_symbols: Array<{
    symbol: string;
    loss_count: number;
    total_loss: number;
  }>;
  recent_lessons: Array<{
    id: number;
    symbol: string;
    side: string;
    exit_time: string;
    net_pnl: number;
    loss_category: string;
    lesson_note: string;
  }>;
  recommendations: string[];
  wald_sprt?: {
    lambda_n: number;
    upper_bound: number;
    lower_bound: number;
    status: string;
    n_trades: number;
  };
  kl_drift?: {
    kl_divergence: number;
    drift_status: string;
    is_drifted: boolean;
  };
}

interface LogEntry {
  time: string;
  level: string;
  message: string;
}

const LOSS_CATEGORY_MAP: Record<string, { label: string; color: string; desc: string }> = {
  FALSE_BREAKOUT_WHIPSAW: { label: 'Bẫy Phá Vỡ (Whipsaw)', color: '#EF4444', desc: 'Cắt lỗ nhanh trong <= 3 nến, MFE < 0.5R' },
  PROFIT_GIVEBACK_PRE_BE: { label: 'Tuột Lãi Trước BE', color: '#F59E0B', desc: 'Từng lãi >= +1.0R nhưng bị quét SL trước mốc +1.5R' },
  PYRAMID_PULLBACK_STOP: { label: 'Nhồi Lệnh Quét SL', color: '#8B5CF6', desc: 'Chân nhồi Pyramid bị chạm SL do nhịp hồi' },
  TREND_EXHAUSTION_CHOP: { label: 'Cạn Kiệt & Sideway', color: '#3B82F6', desc: 'Giữ lệnh > 10 nến giằng co rồi dính SL' },
  FEE_SWAP_DRAG: { label: 'Bào Mòn Phí/Swap', color: '#EC4899', desc: 'Lãi gộp dương nhưng lỗ ròng do phí & swap' },
  OTHER_LOSS: { label: 'Lỗ Kỹ Thuật Khác', color: '#6B7280', desc: 'Các trường hợp chạm SL bình thường khác' },
};

export default function App() {
  const [overview, setOverview] = useState<OverviewData | null>(null);
  const [positions, setPositions] = useState<PositionItem[]>([]);
  const [signalRadar, setSignalRadar] = useState<SignalRadarData | null>(null);
  const [trades, setTrades] = useState<ClosedTradeItem[]>([]);
  const [equityHistory, setEquityHistory] = useState<any[]>([]);
  const [postMortem, setPostMortem] = useState<LossPostMortemData | null>(null);
  const [logs, setLogs] = useState<LogEntry[]>([]);
  const [wsConnected, setWsConnected] = useState<boolean>(false);

  // Filters & Tabs
  const [activeTab, setActiveTab] = useState<'TRADES' | 'POSTMORTEM' | 'CHARTS'>('TRADES');
  const [tradeOutcomeFilter, setTradeOutcomeFilter] = useState<'ALL' | 'WIN' | 'LOSS' | 'PYRAMID'>('ALL');
  const [tradeMarketFilter, setTradeMarketFilter] = useState<'ALL' | 'CRYPTO' | 'GOLD'>('ALL');
  const [searchQuery, setSearchQuery] = useState<string>('');

  // Security PIN
  const [pin, setPin] = useState<string>(() => localStorage.getItem('dashboard_pin') || '1234');
  const [showPinModal, setShowPinModal] = useState<boolean>(false);
  const [tempPin, setTempPin] = useState<string>('');

  // Modals
  const [killModalOpen, setKillModalOpen] = useState<boolean>(false);
  const [killConfirmText, setKillConfirmText] = useState<string>('');
  const [killPinInput, setKillPinInput] = useState<string>('');
  const [closeTarget, setCloseTarget] = useState<PositionItem | null>(null);
  const [closePinInput, setClosePinInput] = useState<string>('');
  const [actionLoading, setActionLoading] = useState<boolean>(false);
  const [actionMsg, setActionMsg] = useState<{ type: 'success' | 'error'; text: string } | null>(null);

  // Note Modal
  const [selectedTradeForNote, setSelectedTradeForNote] = useState<ClosedTradeItem | null>(null);
  const [lessonNoteText, setLessonNoteText] = useState<string>('');
  const [notePinInput, setNotePinInput] = useState<string>('');

  // Countdown timer
  const [countdownSec, setCountdownSec] = useState<number>(0);

  // 1. WebSocket Live Stream
  useEffect(() => {
    let ws: WebSocket | null = null;
    let reconnectTimeout: any = null;

    const connectWs = () => {
      const loc = window.location;
      const wsProtocol = loc.protocol === 'https:' ? 'wss:' : 'ws:';
      const wsUrl = `${wsProtocol}//${loc.hostname}:${loc.port || '8000'}/ws/live`;

      try {
        ws = new WebSocket(wsUrl);

        ws.onopen = () => {
          setWsConnected(true);
        };

        ws.onmessage = (event) => {
          try {
            const data = JSON.parse(event.data);
            if (data.overview) {
              setOverview(data.overview);
              setCountdownSec(data.overview.next_bar_countdown_sec || 0);
            }
            if (data.positions) {
              setPositions(data.positions);
            }
            if (data.signal_radar) {
              setSignalRadar(data.signal_radar);
            }
            if (data.logs || data.recent_logs) {
              setLogs(data.logs || data.recent_logs);
            }
          } catch (e) {
            console.error('Lỗi parse WS packet:', e);
          }
        };

        ws.onclose = () => {
          setWsConnected(false);
          reconnectTimeout = setTimeout(connectWs, 3000);
        };

        ws.onerror = () => {
          setWsConnected(false);
        };
      } catch (err) {
        setWsConnected(false);
        reconnectTimeout = setTimeout(connectWs, 3000);
      }
    };

    connectWs();
    return () => {
      if (ws) ws.close();
      if (reconnectTimeout) clearTimeout(reconnectTimeout);
    };
  }, []);

  // 2. Countdown 1s
  useEffect(() => {
    const timer = setInterval(() => {
      setCountdownSec((prev) => (prev > 0 ? prev - 1 : 0));
    }, 1000);
    return () => clearInterval(timer);
  }, []);

  // 3. Tải dữ liệu bổ trợ (Trades, Equity History, Post-Mortem)
  const refreshAuxData = async () => {
    try {
      // Trades
      let url = `/api/trades?limit=100`;
      if (tradeMarketFilter !== 'ALL') url += `&market=${tradeMarketFilter}`;
      if (tradeOutcomeFilter !== 'ALL') url += `&outcome=${tradeOutcomeFilter.toLowerCase()}`;
      if (searchQuery.trim()) url += `&search=${encodeURIComponent(searchQuery.trim())}`;
      const trRes = await fetch(url);
      if (trRes.ok) {
        const d = await trRes.json();
        setTrades(d.trades || []);
      }

      // Equity
      const eqRes = await fetch(`/api/equity-history?limit=100`);
      if (eqRes.ok) {
        const d = await eqRes.json();
        setEquityHistory(d.history || []);
      }

      // Signal Radar
      const radarRes = await fetch(`/api/signal-radar`);
      if (radarRes.ok) {
        const d = await radarRes.json();
        setSignalRadar(d);
      }

      // Post-Mortem
      const pmRes = await fetch(`/api/analytics/loss-postmortem`);
      if (pmRes.ok) {
        const d = await pmRes.json();
        setPostMortem(d);
      }
    } catch (e) {
      console.error('Lỗi nạp dữ liệu phụ trợ:', e);
    }
  };

  useEffect(() => {
    refreshAuxData();
    const interval = setInterval(refreshAuxData, 10000);
    return () => clearInterval(interval);
  }, [tradeMarketFilter, tradeOutcomeFilter, searchQuery]);

  // Format Helper
  const formatSecToHms = (sec: number) => {
    const h = Math.floor(sec / 3600);
    const m = Math.floor((sec % 3600) / 60);
    const s = sec % 60;
    return `${h.toString().padStart(2, '0')}:${m.toString().padStart(2, '0')}:${s.toString().padStart(2, '0')}`;
  };

  // Toggle Market
  const handleToggleMarket = async (market: 'crypto' | 'gold', currentVal: boolean) => {
    try {
      const res = await fetch(`/api/control/toggle-market`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-Dashboard-Pin': pin,
        },
        body: JSON.stringify({ market, enabled: !currentVal }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'Lỗi điều khiển');
      setActionMsg({ type: 'success', text: data.message });
    } catch (err: any) {
      setActionMsg({ type: 'error', text: err.message });
    }
  };

  // Close Position
  const handleClosePosition = async () => {
    if (!closeTarget) return;
    setActionLoading(true);
    try {
      const res = await fetch(`/api/control/close-position`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-Dashboard-Pin': closePinInput,
        },
        body: JSON.stringify({
          market: closeTarget.market,
          symbol: closeTarget.symbol,
          ticket: closeTarget.ticket,
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'Lỗi đóng vị thế');
      setActionMsg({ type: 'success', text: data.message });
      setCloseTarget(null);
      setClosePinInput('');
      refreshAuxData();
    } catch (err: any) {
      setActionMsg({ type: 'error', text: err.message });
    } finally {
      setActionLoading(false);
    }
  };

  // Emergency Kill-Switch
  const handleExecuteKillSwitch = async () => {
    if (killConfirmText.trim().toUpperCase() !== 'KILL') {
      setActionMsg({ type: 'error', text: "Vui lòng nhập đúng chữ 'KILL' để xác nhận." });
      return;
    }
    setActionLoading(true);
    try {
      const res = await fetch(`/api/control/kill-switch`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-Dashboard-Pin': killPinInput,
        },
        body: JSON.stringify({ confirmation: 'KILL' }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'Lỗi thực thi Kill-Switch');
      setActionMsg({ type: 'success', text: data.message });
      setKillModalOpen(false);
      setKillConfirmText('');
      setKillPinInput('');
      refreshAuxData();
    } catch (err: any) {
      setActionMsg({ type: 'error', text: err.message });
    } finally {
      setActionLoading(false);
    }
  };

  // Save Lesson Note
  const handleSaveLessonNote = async () => {
    if (!selectedTradeForNote) return;
    setActionLoading(true);
    try {
      const res = await fetch(`/api/trades/${selectedTradeForNote.id}/note`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-Dashboard-Pin': notePinInput || pin,
        },
        body: JSON.stringify({ lesson_note: lessonNoteText }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'Lỗi lưu bài học');
      setActionMsg({ type: 'success', text: data.message });
      setSelectedTradeForNote(null);
      setLessonNoteText('');
      setNotePinInput('');
      refreshAuxData();
    } catch (err: any) {
      setActionMsg({ type: 'error', text: err.message });
    } finally {
      setActionLoading(false);
    }
  };

  const cryptoPositions = positions.filter((p) => p.market === 'CRYPTO');
  const goldPositions = positions.filter((p) => p.market === 'GOLD');

  return (
    <div className="min-h-screen bg-[#0B0E14] text-slate-100 flex flex-col font-sans">
      {/* 1. TOP HEADER */}
      <header className="border-b border-[#1E2636] bg-[#131822]/90 backdrop-blur sticky top-0 z-40 px-6 py-3 flex items-center justify-between">
        <div className="flex items-center gap-4">
          <div className="w-9 h-9 rounded-lg bg-emerald-500/10 border border-emerald-500/30 flex items-center justify-center text-emerald-400 font-bold">
            <Zap className="w-5 h-5 text-emerald-400" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <span className="font-bold text-base tracking-wide text-white">QUANT CONTROL CENTER</span>
              <span className="text-xs px-2 py-0.5 rounded-full bg-emerald-500/10 border border-emerald-500/30 text-emerald-400 font-mono">
                ALPHA v3.8
              </span>
            </div>
            <p className="text-xs text-slate-400">Dual-Market Trading Desk: Binance Futures & MT5 XAUUSD</p>
          </div>
        </div>

        {/* Status Indicators */}
        <div className="flex items-center gap-4 text-xs font-medium">
          {/* WS Status */}
          <div className="flex items-center gap-1.5 px-2.5 py-1 rounded bg-[#0E131E] border border-[#1E2636]">
            <span className={`w-2 h-2 rounded-full ${wsConnected ? 'bg-emerald-400 animate-pulse' : 'bg-red-500'}`} />
            <span className="text-slate-300">{wsConnected ? 'Live WS' : 'WS Disconnected'}</span>
          </div>

          {/* MT5 Indicator */}
          <div className="flex items-center gap-1.5 px-2.5 py-1 rounded bg-[#0E131E] border border-[#1E2636]">
            <span className={`w-2 h-2 rounded-full ${overview?.gold.connected ? 'bg-emerald-400' : 'bg-amber-500'}`} />
            <span className="text-slate-300">MT5 Demo: {overview?.gold.connected ? 'Ready' : 'Offline'}</span>
          </div>

          {/* Hard News Blackout */}
          <div className="flex items-center gap-1.5 px-2.5 py-1 rounded bg-[#0E131E] border border-[#1E2636]">
            <span className={`w-2 h-2 rounded-full ${overview?.news.is_blackout ? 'bg-red-500 animate-ping' : 'bg-emerald-400'}`} />
            <span className={overview?.news.is_blackout ? 'text-red-400 font-bold' : 'text-slate-300'}>
              {overview?.news.is_blackout ? 'NEWS BLACKOUT' : 'News Clear'}
            </span>
          </div>

          {/* 4H Countdown */}
          <div className="flex items-center gap-1.5 px-3 py-1 rounded bg-indigo-500/10 border border-indigo-500/30 text-indigo-300 font-mono">
            <Clock className="w-3.5 h-3.5" />
            <span>4H Bar: {formatSecToHms(countdownSec)}</span>
          </div>

          {/* PIN Setup */}
          <button
            onClick={() => setShowPinModal(true)}
            className="flex items-center gap-1 px-2.5 py-1 rounded bg-[#1B2232] border border-[#273248] text-slate-300 hover:text-white transition"
          >
            <Lock className="w-3.5 h-3.5" />
            <span>PIN ({pin ? '••••' : 'Chưa đặt'})</span>
          </button>

          {/* Emergency Kill Switch */}
          <button
            onClick={() => {
              setKillModalOpen(true);
              setKillConfirmText('');
              setKillPinInput('');
            }}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-red-600/20 border border-red-500/40 text-red-400 hover:bg-red-600 hover:text-white font-bold transition shadow-lg shadow-red-950/40"
          >
            <OctagonAlert className="w-4 h-4" />
            <span>KILL-SWITCH</span>
          </button>
        </div>
      </header>

      {/* Global Alerts */}
      {actionMsg && (
        <div
          className={`px-6 py-2.5 text-xs font-semibold flex items-center justify-between ${
            actionMsg.type === 'success' ? 'bg-emerald-950/80 border-b border-emerald-500/40 text-emerald-300' : 'bg-red-950/80 border-b border-red-500/40 text-red-300'
          }`}
        >
          <span>{actionMsg.text}</span>
          <button onClick={() => setActionMsg(null)} className="hover:opacity-75">
            <X className="w-4 h-4" />
          </button>
        </div>
      )}

      {/* MAIN CONTAINER */}
      <main className="flex-1 p-6 space-y-6 max-w-[1700px] w-full mx-auto">
        {/* TOP KPI CARDS */}
        <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
          {/* Card 1: Unified Capital */}
          <div className="bg-[#131822] border border-[#1E2636] rounded-xl p-4 flex flex-col justify-between">
            <div className="flex items-center justify-between text-slate-400 text-xs">
              <span>UNIFIED TOTAL EQUITY</span>
              <Wallet className="w-4 h-4 text-emerald-400" />
            </div>
            <div className="mt-2">
              <span className="text-2xl font-bold font-mono text-white">
                ${(overview?.total_equity || 9999.07).toLocaleString('en-US', { minimumFractionDigits: 2 })}
              </span>
              <div className="flex items-center gap-1 text-xs mt-1 text-emerald-400">
                <ArrowUpRight className="w-3.5 h-3.5" />
                <span>Unrealized: ${(overview?.total_unrealized_pnl || 0).toFixed(2)}</span>
              </div>
            </div>
          </div>

          {/* Card 2: Crypto Futures Desk */}
          <div className="bg-[#131822] border border-[#1E2636] rounded-xl p-4 flex flex-col justify-between">
            <div className="flex items-center justify-between text-slate-400 text-xs">
              <span>CRYPTO DESK (BINANCE)</span>
              <Zap className="w-4 h-4 text-blue-400" />
            </div>
            <div className="mt-2">
              <span className="text-2xl font-bold font-mono text-blue-400">
                ${(overview?.crypto.equity || 4999.07).toLocaleString('en-US', { minimumFractionDigits: 2 })}
              </span>
              <div className="flex items-center justify-between text-xs mt-1 text-slate-400">
                <span>Leverage: {overview?.crypto.leverage.toFixed(1) || '0.0'}x / 3.5x</span>
                <span>Daily DD: {overview?.crypto.daily_drawdown_pct.toFixed(2) || '0.00'}%</span>
              </div>
            </div>
          </div>

          {/* Card 3: Gold CFD Desk */}
          <div className="bg-[#131822] border border-[#1E2636] rounded-xl p-4 flex flex-col justify-between">
            <div className="flex items-center justify-between text-slate-400 text-xs">
              <span>GOLD DESK (MT5 XAUUSD)</span>
              <Shield className="w-4 h-4 text-amber-400" />
            </div>
            <div className="mt-2">
              <span className="text-2xl font-bold font-mono text-amber-400">
                ${(overview?.gold.equity || 5000.0).toLocaleString('en-US', { minimumFractionDigits: 2 })}
              </span>
              <div className="flex items-center justify-between text-xs mt-1 text-slate-400">
                <span>Free Margin: ${(overview?.gold.free_margin || 5000).toLocaleString('en-US')}</span>
                <span>Unrealized: ${(overview?.gold.unrealized_pnl || 0).toFixed(2)}</span>
              </div>
            </div>
          </div>

          {/* Card 4: Quantitative Performance */}
          <div className="bg-[#131822] border border-[#1E2636] rounded-xl p-4 flex flex-col justify-between">
            <div className="flex items-center justify-between text-slate-400 text-xs">
              <span>OVERALL PERFORMANCE</span>
              <Activity className="w-4 h-4 text-purple-400" />
            </div>
            <div className="mt-2">
              <div className="flex items-baseline gap-2">
                <span className="text-2xl font-bold font-mono text-purple-300">
                  {overview?.performance.profit_factor ? overview.performance.profit_factor.toFixed(2) : '1.68'}
                </span>
                <span className="text-xs text-slate-400">Profit Factor</span>
              </div>
              <div className="flex items-center justify-between text-xs mt-1 text-slate-400">
                <span>Win Rate: {overview?.performance.win_rate ? overview.performance.win_rate.toFixed(1) : '39.6'}%</span>
                <span>Trades: {overview?.performance.total_trades || 0}</span>
              </div>
            </div>
          </div>
        </div>

        {/* 1.5. SIGNAL RADAR & DỰ BÁO TÍN HIỆU 4H */}
        <SignalRadar data={signalRadar} countdownSec={countdownSec} />

        {/* 2. DUAL-DESK SPLIT VIEW (VÀNG 1 BÊN - CRYPTO 1 BÊN) */}
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          {/* LEFT DESK: CRYPTO FUTURES (BINANCE) */}
          <div className="bg-[#131822] border border-[#1E2636] rounded-xl flex flex-col overflow-hidden">
            {/* Desk Header */}
            <div className="px-5 py-3.5 bg-[#171D2A] border-b border-[#1E2636] flex items-center justify-between">
              <div className="flex items-center gap-2">
                <div className="w-2.5 h-2.5 rounded-full bg-blue-400" />
                <h3 className="font-bold text-sm tracking-wide text-white">CRYPTO FUTURES DESK</h3>
                <span className="text-[10px] px-2 py-0.5 rounded bg-blue-500/10 text-blue-400 font-mono">BINANCE 7 COINS</span>
              </div>

              {/* Desk Controls & Metrics */}
              <div className="flex items-center gap-3">
                <div className="text-xs text-slate-400 font-mono">
                  Lev: <span className="text-blue-300 font-bold">{overview?.crypto.leverage.toFixed(1) || '0.0'}x</span>/3.5x
                </div>
                <div className="text-xs text-slate-400 font-mono">
                  DD: <span className="text-amber-400 font-bold">{overview?.crypto.daily_drawdown_pct.toFixed(2) || '0.00'}%</span>/4.0%
                </div>
                <button
                  onClick={() => handleToggleMarket('crypto', overview?.crypto.auto_entry ?? true)}
                  className={`text-xs px-2.5 py-1 rounded font-semibold transition flex items-center gap-1 ${
                    overview?.crypto.auto_entry
                      ? 'bg-emerald-500/20 text-emerald-400 border border-emerald-500/30'
                      : 'bg-red-500/20 text-red-400 border border-red-500/30'
                  }`}
                >
                  <Power className="w-3 h-3" />
                  <span>{overview?.crypto.auto_entry ? 'AUTO ON' : 'PAUSED'}</span>
                </button>
              </div>
            </div>

            {/* Positions Table */}
            <div className="p-4 flex-1 overflow-x-auto min-h-[220px]">
              {cryptoPositions.length === 0 ? (
                <div className="h-full flex flex-col items-center justify-center text-slate-500 py-10 space-y-2">
                  <Layers className="w-8 h-8 opacity-40 text-blue-400" />
                  <p className="text-xs">Chưa có vị thế Crypto mở. Đang chờ nến 4H đóng hoàn toàn.</p>
                </div>
              ) : (
                <table className="w-full text-left text-xs border-collapse">
                  <thead>
                    <tr className="text-slate-400 border-b border-[#1E2636] pb-2 font-mono">
                      <th className="py-2">MÃ</th>
                      <th>CHIỀU</th>
                      <th>SIZE</th>
                      <th>GIÁ VÀO</th>
                      <th>GIÁ HIỆN TẠI</th>
                      <th>LÃI/LỖ</th>
                      <th>R</th>
                      <th>TRẠNG THÁI</th>
                      <th className="text-right">HÀNH ĐỘNG</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#1A2232]">
                    {cryptoPositions.map((pos, idx) => (
                      <tr key={idx} className="hover:bg-[#182030]/50 transition">
                        <td className="py-2.5 font-bold font-mono text-white">
                          <div>{pos.symbol}</div>
                          {pos.next_milestone_label && (
                            <div className="text-[10px] font-normal text-blue-300/80 mt-0.5 whitespace-nowrap">
                              {pos.next_milestone_label}
                            </div>
                          )}
                        </td>
                        <td>
                          <span
                            className={`px-1.5 py-0.5 rounded text-[10px] font-bold ${
                              pos.side === 'BUY' ? 'bg-emerald-500/10 text-emerald-400' : 'bg-red-500/10 text-red-400'
                            }`}
                          >
                            {pos.side}
                          </span>
                        </td>
                        <td className="font-mono">{pos.size}</td>
                        <td className="font-mono">${pos.entry_price.toLocaleString()}</td>
                        <td className="font-mono">${pos.mark_price.toLocaleString()}</td>
                        <td className={`font-mono font-bold ${pos.unrealized_pnl >= 0 ? 'text-emerald-400' : 'text-red-400'}`}>
                          {pos.unrealized_pnl >= 0 ? '+' : ''}${pos.unrealized_pnl.toFixed(2)}
                        </td>
                        <td className="font-mono">
                          <span className={pos.r_multiple >= 1.5 ? 'text-emerald-400 font-bold' : pos.r_multiple < 0 ? 'text-red-400' : 'text-slate-300'}>
                            {pos.r_multiple >= 0 ? '+' : ''}{pos.r_multiple.toFixed(2)}R
                          </span>
                        </td>
                        <td>
                          <div className="flex items-center gap-1">
                            {pos.is_breakeven && (
                              <span className="text-[10px] px-1.5 py-0.5 rounded bg-emerald-500/20 text-emerald-300 font-mono">BE</span>
                            )}
                            {pos.is_pyramided && (
                              <span className="text-[10px] px-1.5 py-0.5 rounded bg-purple-500/20 text-purple-300 font-mono">PYR</span>
                            )}
                            {pos.chandelier_active && (
                              <span className="text-[10px] px-1.5 py-0.5 rounded bg-amber-500/20 text-amber-300 font-mono">TRAIL</span>
                            )}
                            {!pos.is_breakeven && !pos.is_pyramided && (
                              <span className="text-[10px] px-1.5 py-0.5 rounded bg-slate-700 text-slate-300 font-mono">GỐC</span>
                            )}
                          </div>
                        </td>
                        <td className="text-right">
                          <button
                            onClick={() => {
                              setCloseTarget(pos);
                              setClosePinInput('');
                            }}
                            className="text-[11px] px-2 py-0.5 rounded bg-red-500/10 border border-red-500/30 text-red-400 hover:bg-red-500 hover:text-white transition font-medium"
                          >
                            Đóng
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          </div>

          {/* RIGHT DESK: GOLD CFD (MT5 XAUUSD) */}
          <div className="bg-[#131822] border border-[#1E2636] rounded-xl flex flex-col overflow-hidden">
            {/* Desk Header */}
            <div className="px-5 py-3.5 bg-[#171D2A] border-b border-[#1E2636] flex items-center justify-between">
              <div className="flex items-center gap-2">
                <div className="w-2.5 h-2.5 rounded-full bg-amber-400" />
                <h3 className="font-bold text-sm tracking-wide text-white">GOLD CFD DESK</h3>
                <span className="text-[10px] px-2 py-0.5 rounded bg-amber-500/10 text-amber-400 font-mono">MT5 XAUUSD</span>
              </div>

              {/* Desk Controls & Metrics */}
              <div className="flex items-center gap-3">
                <div className="text-xs text-slate-400 font-mono">
                  Margin: <span className="text-amber-300 font-bold">${(overview?.gold.free_margin || 5000).toLocaleString()}</span>
                </div>
                <div className="text-xs text-slate-400 font-mono">
                  Pyramids: <span className="text-emerald-400 font-bold">Max 2 Tầng</span>
                </div>
                <button
                  onClick={() => handleToggleMarket('gold', overview?.gold.auto_entry ?? true)}
                  className={`text-xs px-2.5 py-1 rounded font-semibold transition flex items-center gap-1 ${
                    overview?.gold.auto_entry
                      ? 'bg-emerald-500/20 text-emerald-400 border border-emerald-500/30'
                      : 'bg-red-500/20 text-red-400 border border-red-500/30'
                  }`}
                >
                  <Power className="w-3 h-3" />
                  <span>{overview?.gold.auto_entry ? 'AUTO ON' : 'PAUSED'}</span>
                </button>
              </div>
            </div>

            {/* Positions Table */}
            <div className="p-4 flex-1 overflow-x-auto min-h-[220px]">
              {goldPositions.length === 0 ? (
                <div className="h-full flex flex-col items-center justify-center text-slate-500 py-10 space-y-2">
                  <Shield className="w-8 h-8 opacity-40 text-amber-400" />
                  <p className="text-xs">Chưa có vị thế Vàng mở. Đang chờ tín hiệu Donchian 20/10.</p>
                </div>
              ) : (
                <table className="w-full text-left text-xs border-collapse">
                  <thead>
                    <tr className="text-slate-400 border-b border-[#1E2636] pb-2 font-mono">
                      <th className="py-2">TICKET</th>
                      <th>MÃ</th>
                      <th>CHIỀU</th>
                      <th>LOTS</th>
                      <th>GIÁ VÀO</th>
                      <th>SL HIỆN TẠI</th>
                      <th>LÃI/LỖ</th>
                      <th>R</th>
                      <th>TẦNG NHỒI</th>
                      <th className="text-right">HÀNH ĐỘNG</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#1A2232]">
                    {goldPositions.map((pos, idx) => (
                      <tr key={idx} className="hover:bg-[#182030]/50 transition">
                        <td className="py-2.5 font-mono text-slate-400">#{pos.ticket || idx + 1}</td>
                        <td className="font-bold font-mono text-white">
                          <div>{pos.symbol}</div>
                          {pos.next_milestone_label && (
                            <div className="text-[10px] font-normal text-amber-300/80 mt-0.5 whitespace-nowrap">
                              {pos.next_milestone_label}
                            </div>
                          )}
                        </td>
                        <td>
                          <span
                            className={`px-1.5 py-0.5 rounded text-[10px] font-bold ${
                              pos.side === 'BUY' ? 'bg-emerald-500/10 text-emerald-400' : 'bg-red-500/10 text-red-400'
                            }`}
                          >
                            {pos.side}
                          </span>
                        </td>
                        <td className="font-mono font-bold text-amber-300">{pos.size} Lots</td>
                        <td className="font-mono">${pos.entry_price.toFixed(2)}</td>
                        <td className="font-mono text-slate-300">${pos.stop_loss ? pos.stop_loss.toFixed(2) : '-'}</td>
                        <td className={`font-mono font-bold ${pos.unrealized_pnl >= 0 ? 'text-emerald-400' : 'text-red-400'}`}>
                          {pos.unrealized_pnl >= 0 ? '+' : ''}${pos.unrealized_pnl.toFixed(2)}
                        </td>
                        <td className="font-mono">
                          <span className={pos.r_multiple >= 1.5 ? 'text-emerald-400 font-bold' : pos.r_multiple < 0 ? 'text-red-400' : 'text-slate-300'}>
                            {pos.r_multiple >= 0 ? '+' : ''}{pos.r_multiple.toFixed(2)}R
                          </span>
                        </td>
                        <td>
                          <div className="flex items-center gap-1">
                            {pos.pyramid_level === 2 && (
                              <span className="text-[10px] px-1.5 py-0.5 rounded bg-indigo-500/20 text-indigo-300 font-mono font-bold">
                                PYR-2 (+2.5R)
                              </span>
                            )}
                            {pos.pyramid_level === 1 && (
                              <span className="text-[10px] px-1.5 py-0.5 rounded bg-purple-500/20 text-purple-300 font-mono font-bold">
                                PYR-1 (+1.5R)
                              </span>
                            )}
                            {(!pos.pyramid_level || pos.pyramid_level === 0) && (
                              <span className="text-[10px] px-1.5 py-0.5 rounded bg-slate-700 text-slate-300 font-mono">
                                LỆNH GỐC
                              </span>
                            )}
                            {pos.is_breakeven && (
                              <span className="text-[10px] px-1.5 py-0.5 rounded bg-emerald-500/20 text-emerald-300 font-mono">BE</span>
                            )}
                            {pos.chandelier_active && (
                              <span className="text-[10px] px-1.5 py-0.5 rounded bg-amber-500/20 text-amber-300 font-mono">TRAIL</span>
                            )}
                          </div>
                        </td>
                        <td className="text-right">
                          <button
                            onClick={() => {
                              setCloseTarget(pos);
                              setClosePinInput('');
                            }}
                            className="text-[11px] px-2 py-0.5 rounded bg-red-500/10 border border-red-500/30 text-red-400 hover:bg-red-500 hover:text-white transition font-medium"
                          >
                            Đóng
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          </div>
        </div>

        {/* 3. BOTTOM SECTION: 3 DEDICATED TABS */}
        <div className="bg-[#131822] border border-[#1E2636] rounded-xl overflow-hidden flex flex-col">
          {/* Tab Headers */}
          <div className="border-b border-[#1E2636] bg-[#171D2A] px-5 flex items-center justify-between">
            <div className="flex items-center gap-2">
              <button
                onClick={() => setActiveTab('TRADES')}
                className={`py-3.5 px-4 text-xs font-bold transition flex items-center gap-2 border-b-2 ${
                  activeTab === 'TRADES'
                    ? 'border-emerald-500 text-emerald-400 bg-emerald-500/5'
                    : 'border-transparent text-slate-400 hover:text-slate-200'
                }`}
              >
                <FileText className="w-4 h-4" />
                <span>TRADE HISTORY & NHẬT KÝ LỆNH</span>
              </button>

              <button
                onClick={() => setActiveTab('POSTMORTEM')}
                className={`py-3.5 px-4 text-xs font-bold transition flex items-center gap-2 border-b-2 ${
                  activeTab === 'POSTMORTEM'
                    ? 'border-purple-500 text-purple-400 bg-purple-500/5'
                    : 'border-transparent text-slate-400 hover:text-slate-200'
                }`}
              >
                <BookOpen className="w-4 h-4" />
                <span>LOSS POST-MORTEM & RÚT KINH NGHIỆM</span>
              </button>

              <button
                onClick={() => setActiveTab('CHARTS')}
                className={`py-3.5 px-4 text-xs font-bold transition flex items-center gap-2 border-b-2 ${
                  activeTab === 'CHARTS'
                    ? 'border-blue-500 text-blue-400 bg-blue-500/5'
                    : 'border-transparent text-slate-400 hover:text-slate-200'
                }`}
              >
                <Activity className="w-4 h-4" />
                <span>EQUITY CURVE & LIVE CONSOLE LOGS</span>
              </button>
            </div>

            {/* Quick Actions */}
            {activeTab === 'TRADES' && (
              <div className="flex items-center gap-2 py-2">
                <a
                  href="/api/trades/export.csv"
                  download="closed_trades_v37.csv"
                  className="text-xs px-3 py-1.5 rounded-lg bg-emerald-500/10 border border-emerald-500/30 text-emerald-400 hover:bg-emerald-500 hover:text-white transition flex items-center gap-1.5 font-semibold"
                >
                  <Download className="w-3.5 h-3.5" />
                  <span>XUẤT CSV</span>
                </a>
              </div>
            )}
          </div>

          {/* TAB 1: TRADE HISTORY */}
          {activeTab === 'TRADES' && (
            <div className="p-5 space-y-4">
              {/* Filter Bar */}
              <div className="flex flex-wrap items-center justify-between gap-3 bg-[#0E131E] p-3 rounded-lg border border-[#1E2636]">
                <div className="flex items-center gap-2">
                  <span className="text-xs text-slate-400 font-medium">Thị trường:</span>
                  {(['ALL', 'CRYPTO', 'GOLD'] as const).map((m) => (
                    <button
                      key={m}
                      onClick={() => setTradeMarketFilter(m)}
                      className={`text-xs px-2.5 py-1 rounded font-medium transition ${
                        tradeMarketFilter === m ? 'bg-emerald-500 text-black font-bold' : 'bg-[#182030] text-slate-400 hover:text-white'
                      }`}
                    >
                      {m === 'ALL' ? 'Tất cả' : m}
                    </button>
                  ))}

                  <div className="w-[1px] h-4 bg-[#273248] mx-2" />

                  <span className="text-xs text-slate-400 font-medium">Kết quả:</span>
                  {(['ALL', 'WIN', 'LOSS', 'PYRAMID'] as const).map((out) => (
                    <button
                      key={out}
                      onClick={() => setTradeOutcomeFilter(out)}
                      className={`text-xs px-2.5 py-1 rounded font-medium transition ${
                        tradeOutcomeFilter === out ? 'bg-indigo-500 text-white font-bold' : 'bg-[#182030] text-slate-400 hover:text-white'
                      }`}
                    >
                      {out === 'ALL' ? 'Tất cả' : out === 'WIN' ? 'Thắng' : out === 'LOSS' ? 'Thua' : 'Nhồi Pyramid'}
                    </button>
                  ))}
                </div>

                {/* Search */}
                <div className="relative">
                  <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-2.5" />
                  <input
                    type="text"
                    value={searchQuery}
                    onChange={(e) => setSearchQuery(e.target.value)}
                    placeholder="Tìm theo symbol, lý do, note..."
                    className="bg-[#182030] border border-[#273248] rounded-md pl-8 pr-3 py-1 text-xs text-slate-200 placeholder-slate-500 focus:outline-none focus:border-indigo-500 w-64"
                  />
                </div>
              </div>

              {/* Trades Table */}
              <div className="overflow-x-auto">
                {trades.length === 0 ? (
                  <div className="text-center py-12 text-slate-500 text-xs">Chưa có giao dịch đóng nào khớp với bộ lọc.</div>
                ) : (
                  <table className="w-full text-left text-xs border-collapse">
                    <thead>
                      <tr className="text-slate-400 border-b border-[#1E2636] pb-2 font-mono">
                        <th className="py-2.5">ID</th>
                        <th>THỜI GIAN ĐÓNG</th>
                        <th>SÀN</th>
                        <th>MÃ</th>
                        <th>CHIỀU</th>
                        <th>TẦNG NHỒI</th>
                        <th>ENTRY ➔ EXIT</th>
                        <th>MFE / MAE</th>
                        <th>NET P&L</th>
                        <th>R</th>
                        <th>NGUYÊN NHÂN / CHẨN ĐOÁN</th>
                        <th className="text-right">BÀI HỌC KINH NGHIỆM</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[#1A2232]">
                      {trades.map((tr) => (
                        <tr key={tr.id} className="hover:bg-[#182030]/50 transition">
                          <td className="py-2.5 font-mono text-slate-400">#{tr.id}</td>
                          <td className="font-mono text-slate-300">{tr.exit_time ? tr.exit_time.slice(0, 19).replace('T', ' ') : '-'}</td>
                          <td>
                            <span className={`text-[10px] px-1.5 py-0.5 rounded font-mono ${tr.market === 'CRYPTO' ? 'bg-blue-500/10 text-blue-300' : 'bg-amber-500/10 text-amber-300'}`}>
                              {tr.market}
                            </span>
                          </td>
                          <td className="font-bold font-mono text-white">{tr.symbol}</td>
                          <td>
                            <span className={`px-1.5 py-0.5 rounded text-[10px] font-bold ${tr.side === 'BUY' ? 'bg-emerald-500/10 text-emerald-400' : 'bg-red-500/10 text-red-400'}`}>
                              {tr.side}
                            </span>
                          </td>
                          <td>
                            {tr.pyramid_level === 2 ? (
                              <span className="text-[10px] px-1.5 py-0.5 rounded bg-indigo-500/20 text-indigo-300 font-mono font-bold">Tầng 2 (25%)</span>
                            ) : tr.pyramid_level === 1 || tr.is_pyramid ? (
                              <span className="text-[10px] px-1.5 py-0.5 rounded bg-purple-500/20 text-purple-300 font-mono font-bold">Tầng 1 (50%)</span>
                            ) : (
                              <span className="text-[10px] px-1.5 py-0.5 rounded bg-slate-700 text-slate-300 font-mono">Gốc</span>
                            )}
                          </td>
                          <td className="font-mono text-slate-300">
                            ${tr.entry_price.toLocaleString()} ➔ ${tr.exit_price.toLocaleString()}
                          </td>
                          <td className="font-mono text-slate-400">
                            <span className="text-emerald-400">+{tr.mfe_r ? tr.mfe_r.toFixed(1) : '0.0'}R</span> /{' '}
                            <span className="text-red-400">-{tr.mae_r ? tr.mae_r.toFixed(1) : '0.0'}R</span>
                          </td>
                          <td className={`font-mono font-bold ${tr.net_pnl >= 0 ? 'text-emerald-400' : 'text-red-400'}`}>
                            {tr.net_pnl >= 0 ? '+' : ''}${tr.net_pnl.toFixed(2)}
                          </td>
                          <td className="font-mono">
                            <span className={tr.r_multiple >= 1.5 ? 'text-emerald-400 font-bold' : tr.r_multiple < 0 ? 'text-red-400' : 'text-slate-300'}>
                              {tr.r_multiple >= 0 ? '+' : ''}{tr.r_multiple.toFixed(2)}R
                            </span>
                          </td>
                          <td>
                            {tr.net_pnl < 0 && tr.loss_category ? (
                              <span
                                className="text-[10px] px-2 py-0.5 rounded font-mono font-medium"
                                style={{
                                  backgroundColor: `${LOSS_CATEGORY_MAP[tr.loss_category]?.color || '#6B7280'}20`,
                                  color: LOSS_CATEGORY_MAP[tr.loss_category]?.color || '#9CA3AF',
                                  border: `1px solid ${LOSS_CATEGORY_MAP[tr.loss_category]?.color || '#6B7280'}40`,
                                }}
                              >
                                {LOSS_CATEGORY_MAP[tr.loss_category]?.label || tr.loss_category}
                              </span>
                            ) : (
                              <span className="text-slate-400 font-mono text-[11px]">{tr.exit_reason || 'TAKE_PROFIT'}</span>
                            )}
                          </td>
                          <td className="text-right">
                            {tr.lesson_note ? (
                              <button
                                onClick={() => {
                                  setSelectedTradeForNote(tr);
                                  setLessonNoteText(tr.lesson_note || '');
                                  setNotePinInput('');
                                }}
                                className="text-[11px] text-indigo-300 hover:text-white underline truncate max-w-[200px] inline-block"
                                title={tr.lesson_note}
                              >
                                📝 {tr.lesson_note}
                              </button>
                            ) : (
                              <button
                                onClick={() => {
                                  setSelectedTradeForNote(tr);
                                  setLessonNoteText('');
                                  setNotePinInput('');
                                }}
                                className="text-[11px] px-2 py-0.5 rounded bg-[#1F2737] border border-[#2B364D] text-slate-400 hover:text-indigo-300 transition"
                              >
                                + Ghi chú
                              </button>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </div>
            </div>
          )}

          {/* TAB 2: LOSS POST-MORTEM & RÚT KINH NGHIỆM */}
          {activeTab === 'POSTMORTEM' && (
            <div className="p-6 space-y-6">
              {/* 4 Quantitative Diagnostic Cards */}
              <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
                <div className="bg-[#0E131E] border border-[#1E2636] rounded-xl p-4">
                  <div className="text-xs text-slate-400 flex items-center justify-between">
                    <span>TỔNG THIỆT HẠI LỆNH THUA</span>
                    <TrendingDown className="w-4 h-4 text-red-400" />
                  </div>
                  <div className="mt-2">
                    <span className="text-xl font-bold font-mono text-red-400">
                      -${(postMortem?.total_loss_amount || 0).toLocaleString('en-US', { minimumFractionDigits: 2 })}
                    </span>
                    <p className="text-[11px] text-slate-500 mt-1">Trên tổng {postMortem?.total_losing_trades || 0} lệnh thua</p>
                  </div>
                </div>

                <div className="bg-[#0E131E] border border-[#1E2636] rounded-xl p-4">
                  <div className="text-xs text-slate-400 flex items-center justify-between">
                    <span>LỆNH THUA TỪNG LÃI &gt;= 1.0R</span>
                    <AlertTriangle className="w-4 h-4 text-amber-400" />
                  </div>
                  <div className="mt-2">
                    <span className="text-xl font-bold font-mono text-amber-400">
                      {postMortem?.mfe_gte_1r_pct ? postMortem.mfe_gte_1r_pct.toFixed(1) : '0.0'}%
                    </span>
                    <p className="text-[11px] text-slate-500 mt-1">Cân nhắc hạ mốc kích hoạt Breakeven</p>
                  </div>
                </div>

                <div className="bg-[#0E131E] border border-[#1E2636] rounded-xl p-4">
                  <div className="text-xs text-slate-400 flex items-center justify-between">
                    <span>TỶ LỆ THUA CHÂN NHỒI (PYR)</span>
                    <Layers className="w-4 h-4 text-purple-400" />
                  </div>
                  <div className="mt-2">
                    <span className="text-xl font-bold font-mono text-purple-400">
                      {postMortem?.pyramid_loss_pct ? postMortem.pyramid_loss_pct.toFixed(1) : '0.0'}%
                    </span>
                    <p className="text-[11px] text-slate-500 mt-1">Tỷ trọng lệnh nhồi dính quét điều chỉnh</p>
                  </div>
                </div>

                <div className="bg-[#0E131E] border border-[#1E2636] rounded-xl p-4">
                  <div className="text-xs text-slate-400 flex items-center justify-between">
                    <span>THỜI GIAN GIỮ LỆNH THUA TB</span>
                    <Clock className="w-4 h-4 text-blue-400" />
                  </div>
                  <div className="mt-2">
                    <span className="text-xl font-bold font-mono text-blue-400">
                      {postMortem?.avg_holding_bars ? postMortem.avg_holding_bars.toFixed(1) : '0'} Nến (4H)
                    </span>
                    <p className="text-[11px] text-slate-500 mt-1">Chu kỳ nhận diện tín hiệu sai</p>
                  </div>
                </div>
              </div>

              {/* Alpha v3.9 Live Statistical Telemetry (Wald SPRT & KL-Divergence) */}
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <div className="bg-[#0E131E] border border-[#1E2636] rounded-xl p-4 flex items-center justify-between">
                  <div>
                    <div className="text-xs text-slate-400 font-semibold">WALD SPRT (FORWARD EDGE MONITOR)</div>
                    <div className="mt-1.5 flex items-baseline gap-2.5">
                      <span className="text-xl font-bold font-mono text-white">
                        Λ = {postMortem?.wald_sprt ? postMortem.wald_sprt.lambda_n.toFixed(2) : '0.00'}
                      </span>
                      <span className="text-[11px] font-mono text-slate-400">
                        [Ngưỡng: {postMortem?.wald_sprt?.lower_bound ?? -2.25} ➔ +{postMortem?.wald_sprt?.upper_bound ?? 2.89}]
                      </span>
                    </div>
                    <p className="text-[11px] text-slate-500 mt-1">
                      Đo trên {postMortem?.wald_sprt?.n_trades || 0} lệnh đóng (α=0.05, β=0.10)
                    </p>
                  </div>
                  <span
                    className={`text-xs px-2.5 py-1 rounded font-mono font-bold ${
                      postMortem?.wald_sprt?.status === 'EDGE_CONFIRMED'
                        ? 'bg-emerald-500/20 text-emerald-300 border border-emerald-500/40'
                        : postMortem?.wald_sprt?.status === 'STOP_DRIFT_ALERT'
                        ? 'bg-red-500/20 text-red-300 border border-red-500/40'
                        : 'bg-blue-500/15 text-blue-300 border border-blue-500/30'
                    }`}
                  >
                    {postMortem?.wald_sprt?.status || 'OBSERVING'}
                  </span>
                </div>

                <div className="bg-[#0E131E] border border-[#1E2636] rounded-xl p-4 flex items-center justify-between">
                  <div>
                    <div className="text-xs text-slate-400 font-semibold">D_KL DISTRIBUTION DRIFT ALERT</div>
                    <div className="mt-1.5 flex items-baseline gap-2.5">
                      <span className="text-xl font-bold font-mono text-white">
                        D_KL = {postMortem?.kl_drift ? postMortem.kl_drift.kl_divergence.toFixed(4) : '0.0000'}
                      </span>
                      <span className="text-[11px] font-mono text-slate-400">[Ngưỡng cảnh báo: 0.30]</span>
                    </div>
                    <p className="text-[11px] text-slate-500 mt-1">
                      So sánh phân phối R-multiple hiện tại với giai đoạn trước
                    </p>
                  </div>
                  <span
                    className={`text-xs px-2.5 py-1 rounded font-mono font-bold ${
                      postMortem?.kl_drift?.drift_status === 'HIGH_DRIFT'
                        ? 'bg-red-500/20 text-red-300 border border-red-500/40'
                        : postMortem?.kl_drift?.drift_status === 'MODERATE_DRIFT'
                        ? 'bg-amber-500/20 text-amber-300 border border-amber-500/40'
                        : 'bg-emerald-500/15 text-emerald-300 border border-emerald-500/30'
                    }`}
                  >
                    {postMortem?.kl_drift?.drift_status || 'STABLE'}
                  </span>
                </div>
              </div>

              {/* 2 Main Columns: Charts & Recommendations */}
              <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
                {/* Column Left: Category Breakdown Chart & Top Losing Assets */}
                <div className="space-y-6">
                  {/* Category Breakdown Bar Chart */}
                  <div className="bg-[#0E131E] border border-[#1E2636] rounded-xl p-5">
                    <h4 className="text-sm font-bold text-white mb-4 flex items-center gap-2">
                      <BarChart className="w-4 h-4 text-indigo-400" />
                      <span>PHÂN BỔ NGUYÊN NHÂN THUA LỖ (LOSS CATEGORIES)</span>
                    </h4>
                    <div className="h-64">
                      {postMortem?.category_breakdown && postMortem.category_breakdown.length > 0 ? (
                        <ResponsiveContainer width="100%" height="100%">
                          <BarChart data={postMortem.category_breakdown} layout="vertical" margin={{ left: 20, right: 20, top: 10, bottom: 10 }}>
                            <XAxis type="number" stroke="#64748B" fontSize={11} />
                            <YAxis
                              dataKey="category"
                              type="category"
                              stroke="#64748B"
                              fontSize={10}
                              tickFormatter={(val) => LOSS_CATEGORY_MAP[val]?.label || val}
                              width={140}
                            />
                            <Tooltip
                              contentStyle={{ backgroundColor: '#131822', borderColor: '#273248', borderRadius: 8, fontSize: 12 }}
                              formatter={(val: any, _name: any, item: any) => [
                                `${val} lệnh (${item.payload.pct}%) - Thiệt hại: $${item.payload.total_loss.toLocaleString()}`,
                                'Số lượng'
                              ]}
                            />
                            <Bar dataKey="count" radius={[0, 4, 4, 0]}>
                              {postMortem.category_breakdown.map((entry, index) => (
                                <Cell key={`cell-${index}`} fill={LOSS_CATEGORY_MAP[entry.category]?.color || '#6B7280'} />
                              ))}
                            </Bar>
                          </BarChart>
                        </ResponsiveContainer>
                      ) : (
                        <div className="h-full flex items-center justify-center text-slate-500 text-xs">
                          Chưa có dữ liệu lệnh thua để vẽ biểu đồ phân bổ.
                        </div>
                      )}
                    </div>
                  </div>

                  {/* Top Losing Symbols */}
                  <div className="bg-[#0E131E] border border-[#1E2636] rounded-xl p-5">
                    <h4 className="text-sm font-bold text-white mb-3 flex items-center gap-2">
                      <TrendingDown className="w-4 h-4 text-red-400" />
                      <span>TOP MÃ GÂY THIỆT HẠI LỚN NHẤT</span>
                    </h4>
                    {postMortem?.top_losing_symbols && postMortem.top_losing_symbols.length > 0 ? (
                      <div className="space-y-2">
                        {postMortem.top_losing_symbols.map((item, idx) => (
                          <div key={idx} className="flex items-center justify-between p-2.5 rounded-lg bg-[#141A26] border border-[#1E2636]">
                            <div className="flex items-center gap-2">
                              <span className="font-mono text-xs font-bold text-white">{item.symbol}</span>
                              <span className="text-[11px] text-slate-400">({item.loss_count} lệnh thua)</span>
                            </div>
                            <span className="font-mono text-xs font-bold text-red-400">
                              -${item.total_loss.toLocaleString('en-US', { minimumFractionDigits: 2 })}
                            </span>
                          </div>
                        ))}
                      </div>
                    ) : (
                      <p className="text-xs text-slate-500">Chưa ghi nhận mã thua lỗ vượt trội.</p>
                    )}
                  </div>
                </div>

                {/* Column Right: Actionable Recommendations & Trader Lessons */}
                <div className="space-y-6">
                  {/* Recommendations */}
                  <div className="bg-[#0E131E] border border-[#1E2636] rounded-xl p-5">
                    <h4 className="text-sm font-bold text-amber-300 mb-3 flex items-center gap-2">
                      <Lightbulb className="w-4 h-4 text-amber-400" />
                      <span>ĐỀ XUẤT CẢI TIẾN TỰ ĐỘNG (ACTIONABLE RECOMMENDATIONS)</span>
                    </h4>
                    <div className="space-y-3">
                      {postMortem?.recommendations && postMortem.recommendations.length > 0 ? (
                        postMortem.recommendations.map((rec, idx) => (
                          <div key={idx} className="p-3 rounded-lg bg-amber-500/10 border border-amber-500/30 text-amber-200 text-xs leading-relaxed flex items-start gap-2.5">
                            <span className="font-bold text-amber-400">#{idx + 1}</span>
                            <span>{rec}</span>
                          </div>
                        ))
                      ) : (
                        <p className="text-xs text-slate-400">Hệ thống đang hoạt động tối ưu trong biên độ rủi ro.</p>
                      )}
                    </div>
                  </div>

                  {/* Recent Trader Lessons */}
                  <div className="bg-[#0E131E] border border-[#1E2636] rounded-xl p-5">
                    <h4 className="text-sm font-bold text-white mb-3 flex items-center gap-2">
                      <BookOpen className="w-4 h-4 text-indigo-400" />
                      <span>NHẬT KÝ BÀI HỌC KINH NGHIỆM GẦN NHẤT</span>
                    </h4>
                    <div className="space-y-3 max-h-80 overflow-y-auto">
                      {postMortem?.recent_lessons && postMortem.recent_lessons.length > 0 ? (
                        postMortem.recent_lessons.map((lesson) => (
                          <div key={lesson.id} className="p-3 rounded-lg bg-[#141A26] border border-[#1E2636] text-xs space-y-1.5">
                            <div className="flex items-center justify-between text-slate-400 text-[11px]">
                              <span className="font-bold text-white">Trade #{lesson.id} ({lesson.symbol} {lesson.side})</span>
                              <span className="text-red-400 font-mono font-bold">${lesson.net_pnl.toFixed(2)}</span>
                            </div>
                            <p className="text-indigo-200 bg-indigo-950/40 p-2 rounded border border-indigo-500/20 italic">
                              "{lesson.lesson_note}"
                            </p>
                          </div>
                        ))
                      ) : (
                        <p className="text-xs text-slate-500">Chưa có bài học nào được ghi chú. Hãy nhấn "+ Ghi chú" tại tab Trade History để ghi nhận.</p>
                      )}
                    </div>
                  </div>
                </div>
              </div>
            </div>
          )}

          {/* TAB 3: EQUITY CURVE & LIVE LOGS */}
          {activeTab === 'CHARTS' && (
            <div className="p-6 grid grid-cols-1 lg:grid-cols-2 gap-6">
              {/* Equity Chart */}
              <div className="bg-[#0E131E] border border-[#1E2636] rounded-xl p-5 flex flex-col">
                <h4 className="text-sm font-bold text-white mb-4 flex items-center gap-2">
                  <TrendingUp className="w-4 h-4 text-emerald-400" />
                  <span>ĐƯỜNG CONG TĂNG TRƯỞNG VỐN (EQUITY SNAPSHOTS)</span>
                </h4>
                <div className="h-72 flex-1">
                  {equityHistory.length > 0 ? (
                    <ResponsiveContainer width="100%" height="100%">
                      <AreaChart data={equityHistory}>
                        <defs>
                          <linearGradient id="eqGrad" x1="0" y1="0" x2="0" y2="1">
                            <stop offset="5%" stopColor="#10B981" stopOpacity={0.4} />
                            <stop offset="95%" stopColor="#10B981" stopOpacity={0.0} />
                          </linearGradient>
                        </defs>
                        <CartesianGrid strokeDasharray="3 3" stroke="#1E2636" />
                        <XAxis dataKey="timestamp" stroke="#64748B" fontSize={10} tickFormatter={(val) => val.slice(11, 19)} />
                        <YAxis stroke="#64748B" fontSize={10} domain={['auto', 'auto']} tickFormatter={(v) => `$${v.toLocaleString()}`} />
                        <Tooltip
                          contentStyle={{ backgroundColor: '#131822', borderColor: '#273248', borderRadius: 8, fontSize: 12 }}
                          formatter={(val: any) => [`$${Number(val).toLocaleString()}`, 'Total Equity']}
                        />
                        <Area type="monotone" dataKey="total_equity" stroke="#10B981" strokeWidth={2} fillOpacity={1} fill="url(#eqGrad)" />
                      </AreaChart>
                    </ResponsiveContainer>
                  ) : (
                    <div className="h-full flex items-center justify-center text-slate-500 text-xs">
                      Đang tích lũy các snapshot vốn (định kỳ mỗi 15 phút)...
                    </div>
                  )}
                </div>
              </div>

              {/* Live Console Logs */}
              <div className="bg-[#0E131E] border border-[#1E2636] rounded-xl p-5 flex flex-col h-[340px]">
                <h4 className="text-sm font-bold text-white mb-3 flex items-center justify-between">
                  <div className="flex items-center gap-2">
                    <Activity className="w-4 h-4 text-blue-400" />
                    <span>LIVE CONSOLE STREAM (LOGURU BUFFER)</span>
                  </div>
                  <span className="text-[11px] text-slate-500 font-mono">100 Latest Logs</span>
                </h4>
                <div className="flex-1 bg-black/60 rounded-lg p-3 font-mono text-[11px] overflow-y-auto space-y-1.5 border border-[#1E2636]">
                  {logs.map((lg, idx) => (
                    <div key={idx} className="leading-tight flex items-start gap-2">
                      <span className="text-slate-500">{lg.time}</span>
                      <span
                        className={`font-bold ${
                          lg.level === 'CRITICAL' || lg.level === 'ERROR'
                            ? 'text-red-400'
                            : lg.level === 'WARNING'
                            ? 'text-amber-400'
                            : 'text-emerald-400'
                        }`}
                      >
                        [{lg.level}]
                      </span>
                      <span className="text-slate-300 break-all">{lg.message}</span>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          )}
        </div>
      </main>

      {/* MODAL 1: PIN CONFIGURATION */}
      {showPinModal && (
        <div className="fixed inset-0 bg-black/70 backdrop-blur-sm z-50 flex items-center justify-center p-4">
          <div className="bg-[#131822] border border-[#273248] rounded-xl p-6 max-w-sm w-full space-y-4">
            <h3 className="text-base font-bold text-white flex items-center gap-2">
              <Lock className="w-4 h-4 text-indigo-400" />
              <span>Cấu Hình Mã PIN Dashboard</span>
            </h3>
            <p className="text-xs text-slate-400 leading-relaxed">
              Mã PIN được lưu trên trình duyệt để xác thực khi thực hiện các thao tác quan trọng (đóng lệnh, lưu bài học, kill-switch). Mặc định là 1234.
            </p>
            <input
              type="password"
              maxLength={8}
              value={tempPin}
              onChange={(e) => setTempPin(e.target.value)}
              placeholder="Nhập mã PIN mới..."
              className="w-full bg-[#182030] border border-[#2B364D] rounded-lg px-3 py-2 text-sm text-center tracking-widest text-white focus:outline-none focus:border-indigo-500"
            />
            <div className="flex justify-end gap-2 pt-2">
              <button
                onClick={() => setShowPinModal(false)}
                className="px-3 py-1.5 rounded-lg bg-slate-800 text-xs text-slate-300 hover:bg-slate-700"
              >
                Hủy
              </button>
              <button
                onClick={() => {
                  if (tempPin.trim()) {
                    setPin(tempPin.trim());
                    localStorage.setItem('dashboard_pin', tempPin.trim());
                    setShowPinModal(false);
                    setActionMsg({ type: 'success', text: 'Đã cập nhật mã PIN trên trình duyệt.' });
                  }
                }}
                className="px-4 py-1.5 rounded-lg bg-indigo-600 text-xs text-white font-bold hover:bg-indigo-500"
              >
                Lưu PIN
              </button>
            </div>
          </div>
        </div>
      )}

      {/* MODAL 2: CLOSE POSITION CONFIRMATION */}
      {closeTarget && (
        <div className="fixed inset-0 bg-black/70 backdrop-blur-sm z-50 flex items-center justify-center p-4">
          <div className="bg-[#131822] border border-[#273248] rounded-xl p-6 max-w-sm w-full space-y-4">
            <h3 className="text-base font-bold text-white flex items-center gap-2">
              <AlertTriangle className="w-4 h-4 text-amber-400" />
              <span>Xác Nhận Đóng Vị Thế Bằng Tay</span>
            </h3>
            <div className="bg-[#182030] p-3 rounded-lg text-xs space-y-1 font-mono text-slate-300">
              <div>Thị trường: <span className="font-bold text-white">{closeTarget.market}</span></div>
              <div>Mã: <span className="font-bold text-white">{closeTarget.symbol}</span> ({closeTarget.side})</div>
              <div>Khối lượng: <span className="text-amber-300">{closeTarget.size}</span></div>
              <div>Lãi/Lỗ: <span className={closeTarget.unrealized_pnl >= 0 ? 'text-emerald-400 font-bold' : 'text-red-400 font-bold'}>${closeTarget.unrealized_pnl.toFixed(2)}</span></div>
            </div>
            <p className="text-xs text-slate-400">Vui lòng nhập mã PIN bảo mật để xác nhận đóng:</p>
            <input
              type="password"
              value={closePinInput}
              onChange={(e) => setClosePinInput(e.target.value)}
              placeholder="Nhập PIN (mặc định 1234)..."
              className="w-full bg-[#182030] border border-[#2B364D] rounded-lg px-3 py-2 text-sm text-center tracking-widest text-white focus:outline-none focus:border-red-500"
            />
            <div className="flex justify-end gap-2 pt-2">
              <button
                onClick={() => setCloseTarget(null)}
                className="px-3 py-1.5 rounded-lg bg-slate-800 text-xs text-slate-300 hover:bg-slate-700"
              >
                Hủy
              </button>
              <button
                disabled={actionLoading || !closePinInput}
                onClick={handleClosePosition}
                className="px-4 py-1.5 rounded-lg bg-red-600 text-xs text-white font-bold hover:bg-red-500 disabled:opacity-50"
              >
                {actionLoading ? 'Đang đóng...' : 'Xác Nhận Đóng'}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* MODAL 3: EMERGENCY KILL SWITCH */}
      {killModalOpen && (
        <div className="fixed inset-0 bg-red-950/80 backdrop-blur-md z-50 flex items-center justify-center p-4">
          <div className="bg-[#181116] border border-red-500/60 rounded-xl p-6 max-w-md w-full space-y-4 shadow-2xl">
            <div className="flex items-center gap-3 text-red-400">
              <OctagonAlert className="w-7 h-7" />
              <div>
                <h3 className="text-lg font-bold text-white">KÍCH HOẠT KILL-SWITCH KHẨN CẤP</h3>
                <p className="text-xs text-red-300">Tất toán toàn bộ vị thế trên cả Crypto và MT5 Vàng!</p>
              </div>
            </div>
            <div className="bg-red-500/10 border border-red-500/30 p-3 rounded-lg text-xs text-red-200 space-y-1">
              <p>⚠️ Hành động này sẽ:</p>
              <ul className="list-disc pl-5 space-y-0.5">
                <li>Gửi lệnh Market đóng sạch mọi vị thế mở ngay lập tức.</li>
                <li>Hủy tất cả lệnh chờ limit/stop.</li>
                <li>Khóa chức năng vào lệnh mới trên cả hai phân hệ.</li>
              </ul>
            </div>
            <div className="space-y-2">
              <label className="text-xs text-slate-300">1. Nhập chữ <span className="font-bold text-red-400">KILL</span> để xác nhận:</label>
              <input
                type="text"
                value={killConfirmText}
                onChange={(e) => setKillConfirmText(e.target.value)}
                placeholder="Gõ KILL..."
                className="w-full bg-[#1F151B] border border-red-500/40 rounded-lg px-3 py-2 text-sm text-center font-bold text-white focus:outline-none focus:border-red-500"
              />
            </div>
            <div className="space-y-2">
              <label className="text-xs text-slate-300">2. Nhập mã PIN bảo mật:</label>
              <input
                type="password"
                value={killPinInput}
                onChange={(e) => setKillPinInput(e.target.value)}
                placeholder="Nhập PIN (mặc định 1234)..."
                className="w-full bg-[#1F151B] border border-red-500/40 rounded-lg px-3 py-2 text-sm text-center tracking-widest text-white focus:outline-none focus:border-red-500"
              />
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <button
                onClick={() => setKillModalOpen(false)}
                className="px-3 py-1.5 rounded-lg bg-slate-800 text-xs text-slate-300 hover:bg-slate-700"
              >
                Hủy
              </button>
              <button
                disabled={actionLoading || killConfirmText.trim().toUpperCase() !== 'KILL' || !killPinInput}
                onClick={handleExecuteKillSwitch}
                className="px-5 py-2 rounded-lg bg-red-600 text-xs text-white font-extrabold hover:bg-red-500 disabled:opacity-40 transition shadow-lg shadow-red-900/60"
              >
                {actionLoading ? 'ĐANG KÍCH HOẠT...' : '🚨 THỰC THI KILL-SWITCH'}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* MODAL 4: LESSON NOTE MODAL (POST-MORTEM) */}
      {selectedTradeForNote && (
        <div className="fixed inset-0 bg-black/70 backdrop-blur-sm z-50 flex items-center justify-center p-4">
          <div className="bg-[#131822] border border-[#273248] rounded-xl p-6 max-w-lg w-full space-y-4">
            <h3 className="text-base font-bold text-white flex items-center gap-2">
              <BookOpen className="w-5 h-5 text-indigo-400" />
              <span>Ghi Chú Bài Học Kinh Nghiệm (Trade #{selectedTradeForNote.id})</span>
            </h3>
            <div className="bg-[#182030] p-3 rounded-lg text-xs grid grid-cols-2 gap-2 text-slate-300 font-mono">
              <div>Mã: <span className="font-bold text-white">{selectedTradeForNote.symbol}</span> ({selectedTradeForNote.side})</div>
              <div>Net P&L: <span className={selectedTradeForNote.net_pnl >= 0 ? 'text-emerald-400 font-bold' : 'text-red-400 font-bold'}>${selectedTradeForNote.net_pnl.toFixed(2)}</span></div>
              <div>Lý do thoát: <span className="text-slate-200">{selectedTradeForNote.exit_reason}</span></div>
              <div>Nhóm lỗi: <span className="text-indigo-300">{selectedTradeForNote.loss_category || 'N/A'}</span></div>
            </div>
            <div className="space-y-1.5">
              <label className="text-xs text-slate-400">Ghi lại nhận định, phân tích sai lầm hoặc bài học rút ra:</label>
              <textarea
                rows={4}
                value={lessonNoteText}
                onChange={(e) => setLessonNoteText(e.target.value)}
                placeholder="Ví dụ: Lệnh này bị False Breakout do thị trường chuẩn bị ra tin CPI. Cần siết chặt bộ lọc giờ tin..."
                className="w-full bg-[#182030] border border-[#2B364D] rounded-lg p-3 text-xs text-slate-200 placeholder-slate-500 focus:outline-none focus:border-indigo-500 leading-relaxed"
              />
            </div>
            <div className="flex items-center justify-between pt-2">
              <input
                type="password"
                value={notePinInput}
                onChange={(e) => setNotePinInput(e.target.value)}
                placeholder="PIN xác nhận (1234)..."
                className="bg-[#182030] border border-[#2B364D] rounded-lg px-3 py-1.5 text-xs text-center tracking-widest text-white focus:outline-none w-44"
              />
              <div className="flex gap-2">
                <button
                  onClick={() => setSelectedTradeForNote(null)}
                  className="px-3 py-1.5 rounded-lg bg-slate-800 text-xs text-slate-300 hover:bg-slate-700"
                >
                  Hủy
                </button>
                <button
                  disabled={actionLoading || !lessonNoteText.trim()}
                  onClick={handleSaveLessonNote}
                  className="px-4 py-1.5 rounded-lg bg-indigo-600 text-xs text-white font-bold hover:bg-indigo-500 disabled:opacity-50"
                >
                  {actionLoading ? 'Đang lưu...' : 'Lưu Bài Học'}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
