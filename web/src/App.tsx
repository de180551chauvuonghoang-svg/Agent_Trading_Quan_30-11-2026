import React, { useState, useEffect, useRef } from 'react';
import {
  Activity,
  AlertTriangle,
  ArrowDownRight,
  ArrowUpRight,
  CheckCircle2,
  Clock,
  Layers,
  Lock,
  OctagonAlert,
  Power,
  RefreshCw,
  Scale,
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
  XAxis,
  YAxis,
  Tooltip,
  ResponsiveContainer,
  CartesianGrid
} from 'recharts';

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
  chandelier_active: boolean;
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
  exit_reason: string;
}

interface SystemEventItem {
  id: number;
  timestamp: string;
  level: string;
  category: string;
  symbol?: string;
  message: string;
}

interface LogEntry {
  time: string;
  level: string;
  message: string;
}

export default function App() {
  const [overview, setOverview] = useState<OverviewData | null>(null);
  const [positions, setPositions] = useState<PositionItem[]>([]);
  const [trades, setTrades] = useState<ClosedTradeItem[]>([]);
  const [equityHistory, setEquityHistory] = useState<any[]>([]);
  const [events, setEvents] = useState<SystemEventItem[]>([]);
  const [logs, setLogs] = useState<LogEntry[]>([]);
  const [wsConnected, setWsConnected] = useState<boolean>(false);

  // Filter & Tabs
  const [positionFilter, setPositionFilter] = useState<'ALL' | 'CRYPTO' | 'GOLD'>('ALL');
  const [bottomTab, setBottomTab] = useState<'EQUITY' | 'LOGS'>('EQUITY');

  // Security PIN in localStorage (defaults to 1234)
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
  const [actionError, setActionError] = useState<string>('');

  // 4H Countdown local tick
  const [countdown, setCountdown] = useState<number>(0);

  // Refs
  const logContainerRef = useRef<HTMLDivElement>(null);

  // Save PIN to localStorage
  const handleSavePin = (newPin: string) => {
    setPin(newPin);
    localStorage.setItem('dashboard_pin', newPin);
    setShowPinModal(false);
  };

  // Initial Data Fetch
  const fetchAllData = async () => {
    try {
      const [ovRes, posRes, trRes, eqRes, evRes] = await Promise.all([
        fetch('/api/overview'),
        fetch('/api/positions'),
        fetch('/api/trades?limit=50'),
        fetch('/api/equity-history?limit=100'),
        fetch('/api/events?limit=50'),
      ]);

      if (ovRes.ok) {
        const ovData = await ovRes.json();
        setOverview(ovData);
        setCountdown(ovData.next_bar_countdown_sec || 0);
      }
      if (posRes.ok) {
        const posData = await posRes.json();
        setPositions(posData.positions || []);
      }
      if (trRes.ok) {
        const trData = await trRes.json();
        setTrades(trData.trades || []);
      }
      if (eqRes.ok) {
        const eqData = await eqRes.json();
        setEquityHistory(eqData.history || []);
      }
      if (evRes.ok) {
        const evData = await evRes.json();
        setEvents(evData.events || []);
      }
    } catch (err) {
      console.error('Error fetching dashboard data:', err);
    }
  };

  useEffect(() => {
    fetchAllData();
    const interval = setInterval(fetchAllData, 10000);
    return () => clearInterval(interval);
  }, []);

  // 1-second Countdown timer tick
  useEffect(() => {
    const timer = setInterval(() => {
      setCountdown((prev) => (prev > 0 ? prev - 1 : 14400));
    }, 1000);
    return () => clearInterval(timer);
  }, []);

  // WebSocket Live Stream
  useEffect(() => {
    let ws: WebSocket | null = null;
    let reconnectTimeout: any = null;

    const connectWs = () => {
      const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
      const wsUrl = `${protocol}//${window.location.host}/ws/live`;
      ws = new WebSocket(wsUrl);

      ws.onopen = () => {
        setWsConnected(true);
      };

      ws.onmessage = (event) => {
        try {
          const data = JSON.parse(event.data);
          if (data.type === 'TICK_UPDATE') {
            if (data.overview) setOverview(data.overview);
            if (data.positions) setPositions(data.positions);
            if (data.logs) setLogs(data.logs);
          }
        } catch (e) {
          console.error('WS parse error:', e);
        }
      };

      ws.onclose = () => {
        setWsConnected(false);
        reconnectTimeout = setTimeout(connectWs, 3000);
      };

      ws.onerror = () => {
        ws?.close();
      };
    };

    connectWs();
    return () => {
      ws?.close();
      clearTimeout(reconnectTimeout);
    };
  }, []);

  // Scroll logs to bottom
  useEffect(() => {
    if (logContainerRef.current) {
      logContainerRef.current.scrollTop = logContainerRef.current.scrollHeight;
    }
  }, [logs]);

  // Format Helpers
  const formatMoney = (val: number | undefined) =>
    (val || 0).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });

  const formatCountdown = (totalSec: number) => {
    const h = Math.floor(totalSec / 3600);
    const m = Math.floor((totalSec % 3600) / 60);
    const s = totalSec % 60;
    return `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
  };

  // Actions
  const handleToggleMarket = async (market: 'crypto' | 'gold', currentVal: boolean) => {
    try {
      const res = await fetch('/api/control/toggle-market', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-Dashboard-Pin': pin,
        },
        body: JSON.stringify({ market, enabled: !currentVal }),
      });
      if (res.ok) {
        fetchAllData();
      } else {
        const err = await res.json();
        alert(`Lỗi: ${err.detail || 'Không thể đổi trạng thái nhận lệnh'}`);
      }
    } catch (e) {
      alert(`Lỗi kết nối: ${e}`);
    }
  };

  const handleClosePosition = async () => {
    if (!closeTarget) return;
    setActionLoading(true);
    setActionError('');
    try {
      const res = await fetch('/api/control/close-position', {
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
      if (res.ok) {
        setCloseTarget(null);
        setClosePinInput('');
        fetchAllData();
      } else {
        setActionError(data.detail || 'Không thể đóng lệnh');
      }
    } catch (e) {
      setActionError(`Lỗi kết nối: ${e}`);
    } finally {
      setActionLoading(false);
    }
  };

  const handleKillSwitch = async () => {
    setActionLoading(true);
    setActionError('');
    try {
      const res = await fetch('/api/control/kill-switch', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-Dashboard-Pin': killPinInput,
        },
        body: JSON.stringify({ confirmation: killConfirmText }),
      });
      const data = await res.json();
      if (res.ok) {
        setKillModalOpen(false);
        setKillConfirmText('');
        setKillPinInput('');
        fetchAllData();
        alert('🚨 KILL-SWITCH ĐÃ KÍCH HOẠT: Toàn bộ vị thế đã đóng sạch!');
      } else {
        setActionError(data.detail || 'Không thể kích hoạt Kill-Switch');
      }
    } catch (e) {
      setActionError(`Lỗi kết nối: ${e}`);
    } finally {
      setActionLoading(false);
    }
  };

  const filteredPositions = positions.filter((p) => {
    if (positionFilter === 'ALL') return true;
    return p.market === positionFilter;
  });

  return (
    <div className="min-h-screen bg-[#0B0E14] text-slate-100 flex flex-col selection:bg-blue-600">
      {/* ---------------- 1. HEADER BAR ---------------- */}
      <header className="h-16 border-b border-[#1E2636] bg-[#131822] px-6 flex items-center justify-between sticky top-0 z-40">
        <div className="flex items-center space-x-4">
          <div className="flex items-center space-x-2">
            <div className="w-8 h-8 rounded-lg bg-blue-600 flex items-center justify-center shadow-lg shadow-blue-500/20">
              <Activity className="w-5 h-5 text-white" />
            </div>
            <div>
              <div className="flex items-center space-x-2">
                <span className="font-bold text-base tracking-wide">QUANT CONTROL CENTER</span>
                <span className="px-2 py-0.5 rounded text-xs font-semibold bg-blue-500/10 text-blue-400 border border-blue-500/20">
                  ALPHA v3.6
                </span>
              </div>
            </div>
          </div>

          <div className="h-5 w-px bg-[#1E2636]" />

          {/* Connection Status LEDs */}
          <div className="flex items-center space-x-4 text-xs">
            <div className="flex items-center space-x-1.5" title="Binance Futures WebSocket">
              <span className={`w-2 h-2 rounded-full ${overview?.crypto.connected ? 'bg-emerald-500 shadow-sm shadow-emerald-500/50' : 'bg-rose-500'}`} />
              <span className="text-slate-400">Binance WS</span>
            </div>
            <div className="flex items-center space-x-1.5" title="MetaTrader 5 Demo Terminal">
              <span className={`w-2 h-2 rounded-full ${overview?.gold.connected ? 'bg-emerald-500 shadow-sm shadow-emerald-500/50' : 'bg-rose-500'}`} />
              <span className="text-slate-400">MT5 Terminal</span>
            </div>
            <div className="flex items-center space-x-1.5" title="Hard News Filter USD">
              <span className={`w-2 h-2 rounded-full ${overview?.news.is_blackout ? 'bg-rose-500 animate-ping' : 'bg-emerald-500'}`} />
              <span className={overview?.news.is_blackout ? 'text-rose-400 font-bold' : 'text-slate-400'}>
                {overview?.news.is_blackout ? 'BLACKOUT' : 'News Clear'}
              </span>
            </div>
            <div className="flex items-center space-x-1.5" title="WebSocket Live Stream">
              <span className={`w-2 h-2 rounded-full ${wsConnected ? 'bg-blue-500' : 'bg-amber-500'}`} />
              <span className="text-slate-400">Live WS</span>
            </div>
          </div>
        </div>

        <div className="flex items-center space-x-4">
          {/* 4H Countdown */}
          <div className="flex items-center space-x-2 bg-[#0B0E14] px-3 py-1.5 rounded-lg border border-[#1E2636] text-xs">
            <Clock className="w-4 h-4 text-blue-400" />
            <span className="text-slate-400">Next 4H Bar:</span>
            <span className="font-mono-numbers font-semibold text-blue-400">{formatCountdown(countdown)}</span>
          </div>

          {/* PIN Settings */}
          <button
            onClick={() => {
              setTempPin(pin);
              setShowPinModal(true);
            }}
            className="flex items-center space-x-1.5 px-3 py-1.5 rounded-lg bg-[#1B2230] border border-[#1E2636] hover:bg-slate-800 text-xs text-slate-300 transition"
          >
            <Lock className="w-3.5 h-3.5 text-slate-400" />
            <span>PIN: {pin ? '••••' : 'Chưa đặt'}</span>
          </button>

          {/* Manual Refresh */}
          <button
            onClick={fetchAllData}
            className="p-1.5 rounded-lg bg-[#1B2230] border border-[#1E2636] hover:bg-slate-800 text-slate-400 hover:text-slate-200 transition"
            title="Làm mới dữ liệu"
          >
            <RefreshCw className="w-4 h-4" />
          </button>

          {/* EMERGENCY KILL-SWITCH */}
          <button
            onClick={() => {
              setActionError('');
              setKillConfirmText('');
              setKillPinInput(pin);
              setKillModalOpen(true);
            }}
            className="flex items-center space-x-2 px-4 py-1.5 rounded-lg bg-rose-600 hover:bg-rose-500 active:bg-rose-700 text-white font-bold text-xs shadow-lg shadow-rose-600/30 transition uppercase tracking-wider"
          >
            <OctagonAlert className="w-4 h-4" />
            <span>KILL SWITCH</span>
          </button>
        </div>
      </header>

      {/* ---------------- MAIN VIEW LAYOUT ---------------- */}
      <main className="flex-1 p-6 flex gap-6 max-w-[1920px] w-full mx-auto">
        {/* LEFT / CENTER WORKSPACE (75%) */}
        <div className="flex-1 flex flex-col space-y-6">
          {/* ---------------- 2. FOUR KPI CARDS ---------------- */}
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
            {/* Card 1: Unified Portfolio Equity */}
            <div className="bg-[#131822] border border-[#1E2636] rounded-xl p-4 flex flex-col justify-between">
              <div className="flex items-center justify-between text-xs text-slate-400">
                <span className="font-semibold uppercase tracking-wider">Unified Equity</span>
                <Wallet className="w-4 h-4 text-blue-400" />
              </div>
              <div className="my-2">
                <div className="text-2xl font-bold font-mono-numbers text-white">
                  ${formatMoney(overview?.total_equity)}
                </div>
                <div className="flex items-center space-x-1.5 text-xs mt-1">
                  <span className="text-slate-400">Win Rate:</span>
                  <span className="font-semibold text-emerald-400 font-mono-numbers">
                    {overview?.performance.win_rate || 0}%
                  </span>
                  <span className="text-slate-600">|</span>
                  <span className="text-slate-400">Net:</span>
                  <span className={`font-semibold font-mono-numbers ${(overview?.performance.total_net_pnl || 0) >= 0 ? 'text-emerald-400' : 'text-rose-400'}`}>
                    {(overview?.performance.total_net_pnl || 0) >= 0 ? '+' : ''}${formatMoney(overview?.performance.total_net_pnl)}
                  </span>
                </div>
              </div>
              <div className="text-[11px] text-slate-500 flex justify-between border-t border-[#1E2636]/60 pt-2">
                <span>Crypto: ${formatMoney(overview?.crypto.equity)}</span>
                <span>Gold: ${formatMoney(overview?.gold.equity)}</span>
              </div>
            </div>

            {/* Card 2: Unrealized PnL & Exposure */}
            <div className="bg-[#131822] border border-[#1E2636] rounded-xl p-4 flex flex-col justify-between">
              <div className="flex items-center justify-between text-xs text-slate-400">
                <span className="font-semibold uppercase tracking-wider">Unrealized PnL</span>
                <Activity className="w-4 h-4 text-emerald-400" />
              </div>
              <div className="my-2">
                <div className={`text-2xl font-bold font-mono-numbers flex items-center space-x-1 ${(overview?.total_unrealized_pnl || 0) >= 0 ? 'text-emerald-400' : 'text-rose-400'}`}>
                  {(overview?.total_unrealized_pnl || 0) >= 0 ? (
                    <ArrowUpRight className="w-6 h-6 inline" />
                  ) : (
                    <ArrowDownRight className="w-6 h-6 inline" />
                  )}
                  <span>{(overview?.total_unrealized_pnl || 0) >= 0 ? '+' : ''}${formatMoney(overview?.total_unrealized_pnl)}</span>
                </div>
                <div className="text-xs text-slate-400 mt-1 flex items-center space-x-2">
                  <span>Vị thế mở:</span>
                  <span className="px-2 py-0.5 rounded bg-blue-500/10 text-blue-400 font-semibold font-mono-numbers">
                    {positions.length} active
                  </span>
                </div>
              </div>
              <div className="text-[11px] text-slate-500 flex justify-between border-t border-[#1E2636]/60 pt-2">
                <span>Total Trades: {overview?.performance.total_trades || 0}</span>
                <span>Pyramids: {overview?.performance.pyramid_trades || 0}</span>
              </div>
            </div>

            {/* Card 3: Crypto Portfolio Heat */}
            <div className="bg-[#131822] border border-[#1E2636] rounded-xl p-4 flex flex-col justify-between">
              <div className="flex items-center justify-between text-xs text-slate-400">
                <span className="font-semibold uppercase tracking-wider">Crypto Heat & Leverage</span>
                <Scale className="w-4 h-4 text-amber-400" />
              </div>
              <div className="my-2">
                <div className="flex items-baseline space-x-2">
                  <span className="text-2xl font-bold font-mono-numbers text-white">
                    {overview?.crypto.leverage || 0}x
                  </span>
                  <span className="text-xs text-slate-400">/ max {overview?.crypto.max_leverage || 3.5}x</span>
                </div>
                {/* Progress bar leverage */}
                <div className="w-full bg-[#0B0E14] h-1.5 rounded-full overflow-hidden mt-2">
                  <div
                    className="bg-amber-400 h-full rounded-full transition-all duration-500"
                    style={{ width: `${Math.min(((overview?.crypto.leverage || 0) / (overview?.crypto.max_leverage || 3.5)) * 100, 100)}%` }}
                  />
                </div>
              </div>
              <div className="text-[11px] text-slate-400 flex justify-between border-t border-[#1E2636]/60 pt-2">
                <span>Daily Drawdown:</span>
                <span className={`font-mono-numbers font-semibold ${(overview?.crypto.daily_drawdown_pct || 0) > 2 ? 'text-amber-400' : 'text-slate-300'}`}>
                  {overview?.crypto.daily_drawdown_pct || 0}% / 4.0%
                </span>
              </div>
            </div>

            {/* Card 4: MT5 Gold Account */}
            <div className="bg-[#131822] border border-[#1E2636] rounded-xl p-4 flex flex-col justify-between">
              <div className="flex items-center justify-between text-xs text-slate-400">
                <span className="font-semibold uppercase tracking-wider">MT5 Gold Account</span>
                <Zap className="w-4 h-4 text-yellow-400" />
              </div>
              <div className="my-2">
                <div className="text-2xl font-bold font-mono-numbers text-white">
                  ${formatMoney(overview?.gold.equity)}
                </div>
                <div className="text-xs text-slate-400 mt-1 flex justify-between">
                  <span>Balance: ${formatMoney(overview?.gold.balance)}</span>
                  <span className={`font-mono-numbers font-semibold ${(overview?.gold.unrealized_pnl || 0) >= 0 ? 'text-emerald-400' : 'text-rose-400'}`}>
                    {(overview?.gold.unrealized_pnl || 0) >= 0 ? '+' : ''}${formatMoney(overview?.gold.unrealized_pnl)}
                  </span>
                </div>
              </div>
              <div className="text-[11px] text-slate-500 flex justify-between border-t border-[#1E2636]/60 pt-2">
                <span>Free Margin:</span>
                <span className="font-mono-numbers text-slate-300">${formatMoney(overview?.gold.free_margin)}</span>
              </div>
            </div>
          </div>

          {/* ---------------- 3. UNIFIED ACTIVE POSITIONS TABLE ---------------- */}
          <div className="bg-[#131822] border border-[#1E2636] rounded-xl overflow-hidden flex flex-col">
            <div className="px-6 py-4 border-b border-[#1E2636] flex items-center justify-between">
              <div className="flex items-center space-x-3">
                <Layers className="w-5 h-5 text-blue-400" />
                <h2 className="text-sm font-bold uppercase tracking-wider text-slate-200">
                  Vị Thế Đang Mở Hợp Nhất (Unified Active Positions)
                </h2>
                <span className="px-2 py-0.5 rounded-full text-xs font-semibold bg-blue-500/10 text-blue-400 font-mono-numbers">
                  {filteredPositions.length}
                </span>
              </div>

              {/* Filter Pills */}
              <div className="flex items-center space-x-1.5 bg-[#0B0E14] p-1 rounded-lg border border-[#1E2636] text-xs">
                {(['ALL', 'CRYPTO', 'GOLD'] as const).map((mode) => (
                  <button
                    key={mode}
                    onClick={() => setPositionFilter(mode)}
                    className={`px-3 py-1 rounded-md font-medium transition ${
                      positionFilter === mode ? 'bg-blue-600 text-white shadow-sm' : 'text-slate-400 hover:text-slate-200'
                    }`}
                  >
                    {mode === 'ALL' ? 'Tất cả' : mode === 'CRYPTO' ? 'Crypto (Binance)' : 'Vàng (MT5)'}
                  </button>
                ))}
              </div>
            </div>

            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="bg-[#0B0E14] text-slate-400 font-semibold uppercase tracking-wider border-b border-[#1E2636]">
                  <tr>
                    <th className="px-6 py-3">Thị Trường</th>
                    <th className="px-6 py-3">Symbol</th>
                    <th className="px-6 py-3">Side</th>
                    <th className="px-6 py-3 text-right">Khối Lượng</th>
                    <th className="px-6 py-3 text-right">Entry Price</th>
                    <th className="px-6 py-3 text-right">Mark Price</th>
                    <th className="px-6 py-3 text-right">Stop Loss</th>
                    <th className="px-6 py-3 text-right">PnL Chưa Đóng</th>
                    <th className="px-6 py-3 text-center">R-Multiple</th>
                    <th className="px-6 py-3 text-center">Trạng Thái v3.6</th>
                    <th className="px-6 py-3 text-center">Hành Động</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#1E2636]/60">
                  {filteredPositions.length === 0 ? (
                    <tr>
                      <td colSpan={11} className="px-6 py-10 text-center text-slate-500">
                        Hiện không có vị thế mở nào đang chạy.
                      </td>
                    </tr>
                  ) : (
                    filteredPositions.map((pos, idx) => (
                      <tr key={idx} className="hover:bg-[#1B2230]/40 transition">
                        <td className="px-6 py-3.5">
                          <span className={`px-2 py-0.5 rounded text-[10px] font-bold ${pos.market === 'CRYPTO' ? 'bg-amber-500/10 text-amber-400 border border-amber-500/20' : 'bg-yellow-500/10 text-yellow-400 border border-yellow-500/20'}`}>
                            {pos.market}
                          </span>
                        </td>
                        <td className="px-6 py-3.5 font-bold font-mono-numbers text-white">
                          {pos.symbol}
                        </td>
                        <td className="px-6 py-3.5">
                          <span className={`px-2 py-0.5 rounded text-xs font-bold ${pos.side === 'BUY' ? 'bg-emerald-500/10 text-emerald-400' : 'bg-rose-500/10 text-rose-400'}`}>
                            {pos.side}
                          </span>
                        </td>
                        <td className="px-6 py-3.5 text-right font-mono-numbers text-slate-300">
                          {pos.size} {pos.market === 'GOLD' ? 'Lots' : ''}
                        </td>
                        <td className="px-6 py-3.5 text-right font-mono-numbers text-slate-300">
                          ${formatMoney(pos.entry_price)}
                        </td>
                        <td className="px-6 py-3.5 text-right font-mono-numbers text-slate-200 font-semibold">
                          ${formatMoney(pos.mark_price)}
                        </td>
                        <td className="px-6 py-3.5 text-right font-mono-numbers text-rose-400">
                          ${formatMoney(pos.stop_loss)}
                        </td>
                        <td className={`px-6 py-3.5 text-right font-mono-numbers font-bold ${pos.unrealized_pnl >= 0 ? 'text-emerald-400' : 'text-rose-400'}`}>
                          {pos.unrealized_pnl >= 0 ? '+' : ''}${formatMoney(pos.unrealized_pnl)}
                        </td>
                        <td className="px-6 py-3.5 text-center">
                          <span className={`px-2 py-0.5 rounded text-xs font-mono-numbers font-bold ${pos.r_multiple >= 1.5 ? 'bg-emerald-500/20 text-emerald-400' : pos.r_multiple >= 0 ? 'bg-blue-500/10 text-blue-400' : 'bg-rose-500/10 text-rose-400'}`}>
                            {pos.r_multiple >= 0 ? '+' : ''}{pos.r_multiple}R
                          </span>
                        </td>
                        <td className="px-6 py-3.5 text-center">
                          <div className="flex items-center justify-center space-x-1">
                            {pos.is_breakeven && (
                              <span className="px-1.5 py-0.5 rounded text-[10px] font-bold bg-blue-500/20 text-blue-400 border border-blue-500/30" title="Breakeven Đã Khóa">
                                BE
                              </span>
                            )}
                            {pos.is_pyramided && (
                              <span className="px-1.5 py-0.5 rounded text-[10px] font-bold bg-emerald-500/20 text-emerald-400 border border-emerald-500/30" title="Pyramid 50% Active">
                                PYR
                              </span>
                            )}
                            {pos.chandelier_active && (
                              <span className="px-1.5 py-0.5 rounded text-[10px] font-bold bg-purple-500/20 text-purple-400 border border-purple-500/30" title="Chandelier Trailing">
                                TRAIL
                              </span>
                            )}
                            {!pos.is_breakeven && !pos.is_pyramided && !pos.chandelier_active && (
                              <span className="text-slate-500 text-xs">-</span>
                            )}
                          </div>
                        </td>
                        <td className="px-6 py-3.5 text-center">
                          <button
                            onClick={() => {
                              setCloseTarget(pos);
                              setClosePinInput(pin);
                              setActionError('');
                            }}
                            className="px-2.5 py-1 rounded bg-rose-500/10 hover:bg-rose-500 text-rose-400 hover:text-white border border-rose-500/20 font-semibold transition"
                          >
                            Đóng
                          </button>
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </div>

          {/* ---------------- 5. BOTTOM TABS: EQUITY CURVE / LOGS ---------------- */}
          <div className="bg-[#131822] border border-[#1E2636] rounded-xl flex-1 flex flex-col overflow-hidden min-h-[380px]">
            <div className="px-6 py-3 border-b border-[#1E2636] flex items-center justify-between bg-[#0B0E14]">
              <div className="flex items-center space-x-2">
                <button
                  onClick={() => setBottomTab('EQUITY')}
                  className={`px-4 py-1.5 rounded-lg text-xs font-semibold transition ${
                    bottomTab === 'EQUITY' ? 'bg-blue-600 text-white shadow-md' : 'text-slate-400 hover:text-slate-200'
                  }`}
                >
                  Đường Cong Vốn & Lệnh Đã Đóng (SQLite)
                </button>
                <button
                  onClick={() => setBottomTab('LOGS')}
                  className={`px-4 py-1.5 rounded-lg text-xs font-semibold transition ${
                    bottomTab === 'LOGS' ? 'bg-blue-600 text-white shadow-md' : 'text-slate-400 hover:text-slate-200'
                  }`}
                >
                  Live Logs & Sự Kiện v3.6 ({events.length})
                </button>
              </div>
            </div>

            <div className="p-6 flex-1 flex flex-col">
              {bottomTab === 'EQUITY' ? (
                <div className="flex flex-col space-y-6">
                  {/* Equity Curve Chart */}
                  <div className="h-64 w-full">
                    <ResponsiveContainer width="100%" height="100%">
                      <AreaChart data={equityHistory}>
                        <defs>
                          <linearGradient id="equityGrad" x1="0" y1="0" x2="0" y2="1">
                            <stop offset="5%" stopColor="#3B82F6" stopOpacity={0.4} />
                            <stop offset="95%" stopColor="#3B82F6" stopOpacity={0.0} />
                          </linearGradient>
                        </defs>
                        <CartesianGrid strokeDasharray="3 3" stroke="#1E2636" />
                        <XAxis
                          dataKey="timestamp"
                          stroke="#64748B"
                          fontSize={11}
                          tickFormatter={(v) => v ? v.slice(11, 16) : ''}
                        />
                        <YAxis
                          stroke="#64748B"
                          fontSize={11}
                          domain={['auto', 'auto']}
                          tickFormatter={(v) => `$${v.toLocaleString()}`}
                        />
                        <Tooltip
                          contentStyle={{ backgroundColor: '#131822', borderColor: '#1E2636', borderRadius: '8px' }}
                          formatter={(value: any) => [`$${formatMoney(Number(value))}`, 'Total Equity']}
                        />
                        <Area
                          type="monotone"
                          dataKey="total_equity"
                          stroke="#3B82F6"
                          strokeWidth={2}
                          fillOpacity={1}
                          fill="url(#equityGrad)"
                        />
                      </AreaChart>
                    </ResponsiveContainer>
                  </div>

                  {/* Closed Trades Subtable */}
                  <div className="overflow-x-auto">
                    <h3 className="text-xs font-bold uppercase text-slate-400 mb-2">
                      Lịch Sử Giao Dịch Gần Nhất (Closed Trades Table)
                    </h3>
                    <table className="w-full text-left text-xs">
                      <thead className="bg-[#0B0E14] text-slate-400 font-semibold uppercase border-b border-[#1E2636]">
                        <tr>
                          <th className="px-4 py-2">ID</th>
                          <th className="px-4 py-2">Symbol</th>
                          <th className="px-4 py-2">Side</th>
                          <th className="px-4 py-2 text-right">Entry</th>
                          <th className="px-4 py-2 text-right">Exit</th>
                          <th className="px-4 py-2 text-right">Net PnL</th>
                          <th className="px-4 py-2 text-center">R-Multiple</th>
                          <th className="px-4 py-2 text-center">Pyramid?</th>
                          <th className="px-4 py-2">Lý Do Đóng</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-[#1E2636]/40">
                        {trades.slice(0, 8).map((tr) => (
                          <tr key={tr.id} className="hover:bg-[#1B2230]/30">
                            <td className="px-4 py-2 text-slate-500">#{tr.id}</td>
                            <td className="px-4 py-2 font-mono-numbers font-semibold text-white">{tr.symbol}</td>
                            <td className="px-4 py-2">
                              <span className={`px-1.5 py-0.5 rounded text-[10px] font-bold ${tr.side === 'BUY' ? 'text-emerald-400' : 'text-rose-400'}`}>
                                {tr.side}
                              </span>
                            </td>
                            <td className="px-4 py-2 text-right font-mono-numbers">${formatMoney(tr.entry_price)}</td>
                            <td className="px-4 py-2 text-right font-mono-numbers">${formatMoney(tr.exit_price)}</td>
                            <td className={`px-4 py-2 text-right font-mono-numbers font-bold ${tr.net_pnl >= 0 ? 'text-emerald-400' : 'text-rose-400'}`}>
                              {tr.net_pnl >= 0 ? '+' : ''}${formatMoney(tr.net_pnl)}
                            </td>
                            <td className="px-4 py-2 text-center font-mono-numbers">
                              <span className={tr.r_multiple >= 1.5 ? 'text-emerald-400 font-bold' : ''}>
                                {tr.r_multiple >= 0 ? '+' : ''}{tr.r_multiple}R
                              </span>
                            </td>
                            <td className="px-4 py-2 text-center">
                              {tr.is_pyramid ? (
                                <span className="px-1.5 py-0.5 rounded text-[10px] font-bold bg-emerald-500/20 text-emerald-400">
                                  YES
                                </span>
                              ) : (
                                <span className="text-slate-500">No</span>
                              )}
                            </td>
                            <td className="px-4 py-2 text-slate-400 text-[11px] truncate max-w-[200px]">{tr.exit_reason}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              ) : (
                <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 flex-1">
                  {/* Realtime Stream Logs */}
                  <div className="flex flex-col bg-[#0B0E14] border border-[#1E2636] rounded-lg p-3 font-mono text-xs">
                    <span className="text-slate-400 font-bold mb-2 uppercase text-[11px]">
                      Live Console Stream (loguru)
                    </span>
                    <div ref={logContainerRef} className="flex-1 overflow-y-auto space-y-1 max-h-[300px]">
                      {logs.map((log, i) => (
                        <div key={i} className="flex items-start space-x-2 text-[11px]">
                          <span className="text-slate-500">{log.time}</span>
                          <span className={log.level === 'CRITICAL' || log.level === 'ERROR' ? 'text-rose-400 font-bold' : log.level === 'WARNING' ? 'text-amber-400' : 'text-blue-400'}>
                            [{log.level}]
                          </span>
                          <span className="text-slate-300 break-all">{log.message}</span>
                        </div>
                      ))}
                    </div>
                  </div>

                  {/* System Events v3.6 */}
                  <div className="flex flex-col bg-[#0B0E14] border border-[#1E2636] rounded-lg p-3 font-mono text-xs">
                    <span className="text-slate-400 font-bold mb-2 uppercase text-[11px]">
                      Alpha v3.6 Events (SQLite Store)
                    </span>
                    <div className="flex-1 overflow-y-auto space-y-1.5 max-h-[300px]">
                      {events.map((ev) => (
                        <div key={ev.id} className="p-2 rounded bg-[#131822] border border-[#1E2636] text-[11px]">
                          <div className="flex items-center justify-between text-slate-400 mb-1">
                            <span className="font-bold text-blue-400">{ev.category}</span>
                            <span className="text-[10px] text-slate-500">{ev.timestamp.slice(11, 19)} UTC</span>
                          </div>
                          <div className="text-slate-200">{ev.message}</div>
                        </div>
                      ))}
                    </div>
                  </div>
                </div>
              )}
            </div>
          </div>
        </div>

        {/* ---------------- 4. RIGHT SIDEBAR (25%) ---------------- */}
        <aside className="w-80 flex flex-col space-y-6">
          {/* Market Auto-Entry Toggles */}
          <div className="bg-[#131822] border border-[#1E2636] rounded-xl p-5 space-y-4">
            <div className="flex items-center space-x-2 text-xs font-bold uppercase tracking-wider text-slate-300">
              <Sliders className="w-4 h-4 text-blue-400" />
              <span>Auto-Entry Controllers</span>
            </div>

            {/* Crypto Toggle */}
            <div className="flex items-center justify-between p-3 rounded-lg bg-[#0B0E14] border border-[#1E2636]">
              <div>
                <div className="font-semibold text-xs text-white">Binance 5-Coin</div>
                <div className="text-[11px] text-slate-400">Tự động mở lệnh mới</div>
              </div>
              <button
                onClick={() => handleToggleMarket('crypto', Boolean(overview?.crypto.auto_entry))}
                className={`w-12 h-6 rounded-full transition p-1 flex items-center ${
                  overview?.crypto.auto_entry ? 'bg-emerald-500 justify-end' : 'bg-slate-700 justify-start'
                }`}
              >
                <div className="w-4 h-4 rounded-full bg-white shadow-md" />
              </button>
            </div>

            {/* Gold MT5 Toggle */}
            <div className="flex items-center justify-between p-3 rounded-lg bg-[#0B0E14] border border-[#1E2636]">
              <div>
                <div className="font-semibold text-xs text-white">MT5 Gold (XAUUSD)</div>
                <div className="text-[11px] text-slate-400">Tự động mở lệnh mới</div>
              </div>
              <button
                onClick={() => handleToggleMarket('gold', Boolean(overview?.gold.auto_entry))}
                className={`w-12 h-6 rounded-full transition p-1 flex items-center ${
                  overview?.gold.auto_entry ? 'bg-emerald-500 justify-end' : 'bg-slate-700 justify-start'
                }`}
              >
                <div className="w-4 h-4 rounded-full bg-white shadow-md" />
              </button>
            </div>
          </div>

          {/* Hard News Filter USD & Blackout Warning */}
          <div className="bg-[#131822] border border-[#1E2636] rounded-xl p-5 space-y-4">
            <div className="flex items-center justify-between">
              <div className="flex items-center space-x-2 text-xs font-bold uppercase tracking-wider text-slate-300">
                <ShieldAlert className="w-4 h-4 text-amber-400" />
                <span>ForexFactory News</span>
              </div>
              <span className={`px-2 py-0.5 rounded text-[10px] font-bold ${overview?.news.is_blackout ? 'bg-rose-500/20 text-rose-400 animate-pulse' : 'bg-emerald-500/20 text-emerald-400'}`}>
                {overview?.news.is_blackout ? 'BLACKOUT ON' : 'CLEAR'}
              </span>
            </div>

            <div className="space-y-2.5 max-h-[360px] overflow-y-auto">
              {overview?.news.upcoming_events?.length === 0 ? (
                <div className="text-xs text-slate-500 text-center py-4">
                  Không có tin tức đỏ USD sắp tới.
                </div>
              ) : (
                overview?.news.upcoming_events.map((ev, i) => (
                  <div key={i} className="p-2.5 rounded bg-[#0B0E14] border border-[#1E2636] text-xs">
                    <div className="flex items-center justify-between text-slate-400 mb-1">
                      <span className="font-bold text-amber-400">{ev.country}</span>
                      <span className="text-[10px] text-slate-500">{ev.date_str}</span>
                    </div>
                    <div className="font-medium text-slate-200 line-clamp-2">{ev.title}</div>
                  </div>
                ))
              )}
            </div>
          </div>
        </aside>
      </main>

      {/* ---------------- MODALS ---------------- */}
      {/* 1. SET PIN MODAL */}
      {showPinModal && (
        <div className="fixed inset-0 bg-black/70 backdrop-blur-sm flex items-center justify-center z-50 p-4">
          <div className="bg-[#131822] border border-[#1E2636] rounded-xl p-6 w-full max-w-sm space-y-4 shadow-2xl">
            <div className="flex items-center justify-between">
              <h3 className="font-bold text-sm text-white flex items-center space-x-2">
                <Lock className="w-4 h-4 text-blue-400" />
                <span>Cấu hình PIN Bảng Điều Khiển</span>
              </h3>
              <button onClick={() => setShowPinModal(false)} className="text-slate-400 hover:text-white">
                <X className="w-4 h-4" />
              </button>
            </div>
            <p className="text-xs text-slate-400">
              Mã PIN này được dùng để xác thực lệnh Đóng Vị Thế và kích hoạt Kill-Switch khẩn cấp.
            </p>
            <input
              type="text"
              value={tempPin}
              onChange={(e) => setTempPin(e.target.value)}
              placeholder="Nhập mã PIN (mặc định: 1234)"
              className="w-full bg-[#0B0E14] border border-[#1E2636] rounded-lg px-3 py-2 text-sm text-white font-mono outline-none focus:border-blue-500"
            />
            <div className="flex space-x-2 pt-2">
              <button
                onClick={() => setShowPinModal(false)}
                className="flex-1 py-2 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs text-slate-300 font-semibold"
              >
                Hủy
              </button>
              <button
                onClick={() => handleSavePin(tempPin)}
                className="flex-1 py-2 rounded-lg bg-blue-600 hover:bg-blue-500 text-xs text-white font-semibold"
              >
                Lưu PIN
              </button>
            </div>
          </div>
        </div>
      )}

      {/* 2. CLOSE POSITION MODAL */}
      {closeTarget && (
        <div className="fixed inset-0 bg-black/70 backdrop-blur-sm flex items-center justify-center z-50 p-4">
          <div className="bg-[#131822] border border-[#1E2636] rounded-xl p-6 w-full max-w-sm space-y-4 shadow-2xl">
            <h3 className="font-bold text-sm text-white flex items-center space-x-2">
              <AlertTriangle className="w-4 h-4 text-amber-400" />
              <span>Xác Nhận Đóng Vị Thế</span>
            </h3>
            <p className="text-xs text-slate-300">
              Bạn có chắc chắn muốn đóng vị thế <span className="font-bold text-white">{closeTarget.symbol} ({closeTarget.side} {closeTarget.size})</span> trên sàn {closeTarget.market}?
            </p>
            <div>
              <label className="text-[11px] text-slate-400 block mb-1">Mã PIN xác thực:</label>
              <input
                type="password"
                value={closePinInput}
                onChange={(e) => setClosePinInput(e.target.value)}
                placeholder="Nhập mã PIN"
                className="w-full bg-[#0B0E14] border border-[#1E2636] rounded-lg px-3 py-2 text-sm text-white font-mono outline-none focus:border-blue-500"
              />
            </div>
            {actionError && <div className="text-xs text-rose-400 font-semibold">{actionError}</div>}
            <div className="flex space-x-2 pt-2">
              <button
                onClick={() => setCloseTarget(null)}
                disabled={actionLoading}
                className="flex-1 py-2 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs text-slate-300 font-semibold"
              >
                Hủy
              </button>
              <button
                onClick={handleClosePosition}
                disabled={actionLoading}
                className="flex-1 py-2 rounded-lg bg-rose-600 hover:bg-rose-500 text-xs text-white font-semibold"
              >
                {actionLoading ? 'Đang đóng...' : 'Xác nhận Đóng'}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* 3. EMERGENCY KILL-SWITCH MODAL (2-STEP VERIFICATION) */}
      {killModalOpen && (
        <div className="fixed inset-0 bg-black/80 backdrop-blur-sm flex items-center justify-center z-50 p-4">
          <div className="bg-[#131822] border border-rose-500/50 rounded-xl p-6 w-full max-w-md space-y-4 shadow-2xl shadow-rose-900/30">
            <div className="flex items-center space-x-2 text-rose-400">
              <OctagonAlert className="w-6 h-6" />
              <h3 className="font-bold text-base uppercase tracking-wider text-rose-400">
                Xác Nhận Kích Hoạt Kill-Switch
              </h3>
            </div>
            <div className="p-3 rounded-lg bg-rose-500/10 border border-rose-500/20 text-xs text-rose-300 leading-relaxed">
              <strong>CẢNH BÁO:</strong> Lệnh này sẽ ngay lập tức:
              <ul className="list-disc list-inside mt-1 space-y-0.5">
                <li>Đóng MARKET toàn bộ vị thế trên Binance Futures và MT5.</li>
                <li>Hủy sạch toàn bộ lệnh chờ (Stop Loss, Take Profit).</li>
                <li>Khóa hoàn toàn chức năng nhận lệnh mới của Bot.</li>
              </ul>
            </div>
            <div className="space-y-3">
              <div>
                <label className="text-[11px] text-slate-400 block mb-1">1. Nhập mã PIN bảo mật:</label>
                <input
                  type="password"
                  value={killPinInput}
                  onChange={(e) => setKillPinInput(e.target.value)}
                  placeholder="Mã PIN"
                  className="w-full bg-[#0B0E14] border border-[#1E2636] rounded-lg px-3 py-2 text-sm text-white font-mono outline-none focus:border-rose-500"
                />
              </div>
              <div>
                <label className="text-[11px] text-slate-400 block mb-1">
                  2. Gõ chính xác chữ <span className="font-bold text-rose-400">KILL</span> để xác nhận:
                </label>
                <input
                  type="text"
                  value={killConfirmText}
                  onChange={(e) => setKillConfirmText(e.target.value)}
                  placeholder="Gõ KILL"
                  className="w-full bg-[#0B0E14] border border-[#1E2636] rounded-lg px-3 py-2 text-sm text-white font-mono outline-none focus:border-rose-500 uppercase"
                />
              </div>
            </div>
            {actionError && <div className="text-xs text-rose-400 font-semibold">{actionError}</div>}
            <div className="flex space-x-2 pt-2">
              <button
                onClick={() => setKillModalOpen(false)}
                disabled={actionLoading}
                className="flex-1 py-2.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs text-slate-300 font-semibold"
              >
                Hủy bỏ
              </button>
              <button
                onClick={handleKillSwitch}
                disabled={actionLoading || killConfirmText.trim().toUpperCase() !== 'KILL'}
                className={`flex-1 py-2.5 rounded-lg font-bold text-xs uppercase transition ${
                  killConfirmText.trim().toUpperCase() === 'KILL'
                    ? 'bg-rose-600 hover:bg-rose-500 text-white shadow-lg shadow-rose-600/50'
                    : 'bg-slate-800 text-slate-500 cursor-not-allowed'
                }`}
              >
                {actionLoading ? 'Đang thực thi...' : 'KÍCH HOẠT KILL'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
