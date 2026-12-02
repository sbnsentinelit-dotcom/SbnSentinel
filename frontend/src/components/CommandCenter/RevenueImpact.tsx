import React, { useEffect, useState } from 'react';
import { DollarSign, TrendingUp, ChevronDown, ChevronRight, AlertCircle, CheckCircle } from 'lucide-react';
import { useSelector } from 'react-redux';
import { RootState } from '@/store';
import { fetchWithAuth } from '@/utils/fetchWithAuth';

interface RevenueImpactProps {
  financeOrg?: string;
  setActiveTab?: (tab: string) => void;
}

type DailyReceipt = { date: string; amount: number };

const WEEKDAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
const shortAmount = (v: number) => (v >= 1000 ? `${Math.round(v / 100) / 10}K` : `${Math.round(v)}`);

export const RevenueImpact: React.FC<RevenueImpactProps> = ({ setActiveTab, financeOrg = '' }) => {
  const stats = useSelector((state: RootState) => state.signals.stats);
  const [receipts, setReceipts] = useState<DailyReceipt[]>([]);
  const [currency, setCurrency] = useState('AED');

  useEffect(() => {
    let cancelled = false;
    fetchWithAuth(`${process.env.NEXT_PUBLIC_BACKEND_URL || ''}/api/v1/financial-reports/daily-receipts?days=7${financeOrg ? '&org_id=' + encodeURIComponent(financeOrg) : ''}`)
      .then(async (res) => {
        if (!res.ok) throw new Error(String(res.status));
        const body = await res.json();
        if (!cancelled) { setReceipts(body?.days || []); setCurrency(body?.currency || 'AED'); }
      })
      .catch(() => { if (!cancelled) setReceipts([]); });
    return () => { cancelled = true; };
  }, [financeOrg]);

  // HC16 & CP-15 compliant: Never fabricate financial figures by multiplying action counts.
  // The trend below is drawn only from payments received (stored receipts).
  const weekTotal = receipts.reduce((sum, r) => sum + r.amount, 0);
  const hasFinancialEvidence = weekTotal > 0;
  const resolvedActions = typeof stats.actionsTaken === 'number' ? stats.actionsTaken : 0;
  const criticalCount = typeof stats.criticalEvents === 'number' ? stats.criticalEvents : 0;

  // Chart geometry kept from the original design: x 20..400, y 10 (top) .. 110 (bottom).
  const maxAmount = Math.max(0, ...receipts.map((r) => r.amount));
  const top = maxAmount > 0 ? maxAmount : 1;
  const pointX = (i: number) => (receipts.length > 1 ? 20 + (i * 380) / (receipts.length - 1) : 20);
  const pointY = (v: number) => Math.round((110 - (v / top) * 100) * 10) / 10;
  const points = receipts.map((r, i) => ({ x: Math.round(pointX(i)), y: pointY(r.amount) }));
  const linePath = points.length > 0
    ? points.map((p, i) => `${i === 0 ? 'M' : 'L'}${p.x},${p.y}`).join(' ')
    : 'M20,110 L400,110';
  const areaPath = `${linePath} L400,120 L20,120 Z`;
  const last = points.at(-1) ?? { x: 400, y: 110 };
  const lastAmount = receipts.at(-1)?.amount ?? 0;

  return (
    <div className="relative overflow-hidden bg-gradient-to-br from-[var(--color-surface-raised)] to-[var(--color-surface)] border border-white/10 rounded-[32px] p-6 text-white premium-shadow flex flex-col h-[480px] hover:border-white/30 transition-all duration-500 hover:shadow-[0_20px_50px_rgba(79,70,229,0.2)] group">
      
      {/* Dynamic Background Glow Blobs */}
      <div className="absolute -top-24 -left-24 w-72 h-72 bg-emerald-500/10 rounded-full blur-[80px] pointer-events-none group-hover:bg-emerald-500/15 transition-all duration-700"></div>
      <div className="absolute -bottom-24 -right-24 w-72 h-72 bg-[var(--color-text-primary)]0/10 rounded-full blur-[80px] pointer-events-none group-hover:bg-[var(--color-text-primary)]0/15 transition-all duration-700"></div>

      <div className="flex items-center justify-between mb-6 relative z-10">
        <h3 className="text-base font-extrabold text-white flex items-center gap-2.5">
          <span className="p-2 bg-emerald-500/10 rounded-[16px] border border-emerald-500/20 text-[var(--color-semantic-positive)] shadow-[0_0_15px_rgba(16,185,129,0.15)] flex items-center justify-center">
            <DollarSign className="w-5 h-5" />
          </span>
          <div className="flex flex-col">
            <span className="bg-gradient-to-r from-white via-slate-100 to-slate-400 bg-clip-text text-transparent tracking-wide font-extrabold">Revenue Intelligence</span>
            <span className="text-[9px] text-[var(--color-semantic-positive)] font-bold flex items-center gap-1 mt-0.5">
              <span className="w-1.5 h-1.5 bg-[var(--color-semantic-positive)] rounded-full animate-ping"></span> Real-time Audit Active
            </span>
          </div>
        </h3>
        <button 
          onClick={() => setActiveTab && setActiveTab('revenue-reports')}
          className="text-xs font-bold text-indigo-400 hover:text-indigo-300 transition-colors flex items-center gap-1 cursor-pointer bg-white/5 hover:bg-white/10 px-3.5 py-2 rounded-[14px] border border-white/5 hover:border-white/30"
        >
          Detailed Report <ChevronRight className="w-3.5 h-3.5" />
        </button>
      </div>

      <div className="grid grid-cols-3 gap-3 mb-6 relative z-10">
        {/* Governed Operational Actions */}
        <div className="bg-[#0F172A]/40 border border-emerald-500/15 p-3 rounded-[20px] transition-all duration-300 hover:-translate-y-1 hover:border-emerald-500/30 hover:bg-emerald-950/10 shadow-[inset_0_1px_1px_rgba(255,255,255,0.05)] cursor-default group/card">
          <p className="text-[9px] text-slate-300 uppercase tracking-widest font-extrabold mb-2">Resolved Signals</p>
          <p className="text-xl font-black text-[var(--color-semantic-positive)] mb-1 drop-shadow-[0_0_10px_rgba(16,185,129,0.2)]">{resolvedActions}</p>
          <p className="text-[9px] font-bold text-slate-400 flex items-center gap-1">
            {hasFinancialEvidence ? `+${currency} ${shortAmount(weekTotal)} received this week` : "Financial recovery requires remittance evidence"}
          </p>
        </div>

        {/* Operational Attention Needed */}
        <div className="bg-[#0F172A]/40 border border-rose-500/15 p-3 rounded-[20px] transition-all duration-300 hover:-translate-y-1 hover:border-rose-500/30 hover:bg-rose-950/10 shadow-[inset_0_1px_1px_rgba(255,255,255,0.05)] cursor-default group/card">
          <p className="text-[9px] text-slate-300 uppercase tracking-widest font-extrabold mb-2">Pending Attention</p>
          <p className="text-xl font-black text-[var(--color-semantic-critical)] mb-1 drop-shadow-[0_0_10px_rgba(239,68,68,0.2)]">{criticalCount}</p>
          <p className="text-[9px] font-bold text-slate-400 flex items-center gap-1"><AlertCircle className="w-3 h-3 text-rose-400" /> Active queues</p>
        </div>

        {/* Operational Completion */}
        <div className="bg-[#0F172A]/40 border border-[var(--color-text-primary)]0/15 p-3 rounded-[20px] transition-all duration-300 hover:-translate-y-1 hover:border-white/30 hover:bg-indigo-950/10 shadow-[inset_0_1px_1px_rgba(255,255,255,0.05)] cursor-default group/card">
          <p className="text-[9px] text-slate-300 uppercase tracking-widest font-extrabold mb-2">Queue Resolution</p>
          <p className="text-xl font-black text-[#6366F1] mb-1 drop-shadow-[0_0_10px_rgba(99,102,241,0.2)]">
            {(resolvedActions + criticalCount) > 0 ? Math.round((resolvedActions / (resolvedActions + criticalCount)) * 100) : 0}%
          </p>
          <p className="text-[9px] font-bold text-slate-400 flex items-center gap-1"><CheckCircle className="w-3 h-3 text-indigo-400" /> Operational status</p>
        </div>
      </div>

      <div className="flex-1 flex flex-col relative z-10 bg-[#070B13] border border-white/5 rounded-[24px] p-4">
        <div className="flex justify-between items-center mb-2">
          <h4 className="text-[10px] font-extrabold text-slate-300 uppercase tracking-widest">Revenue Trend (This Week)</h4>
          <span className="flex items-center gap-1 text-[10px] font-bold text-slate-300 border border-white/10 bg-white/5 hover:bg-white/10 px-2 py-1 rounded-[8px] cursor-pointer transition-colors">
            7 Days <ChevronDown className="w-3 h-3" />
          </span>
        </div>
        
        <div className="relative flex-1 w-full mt-2">
           <svg viewBox="0 0 400 120" className="w-full h-full overflow-visible" preserveAspectRatio="none">
              <defs>
                <linearGradient id="colorRevenueDark" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="5%" stopColor="var(--color-semantic-positive)" stopOpacity={0.25}/>
                  <stop offset="95%" stopColor="var(--color-semantic-positive)" stopOpacity={0}/>
                </linearGradient>
                <filter id="chartGlow" x="-20%" y="-20%" width="140%" height="140%">
                  <feGaussianBlur stdDeviation="3.5" result="blur" />
                  <feMerge>
                    <feMergeNode in="blur" />
                    <feMergeNode in="SourceGraphic" />
                  </feMerge>
                </filter>
              </defs>
              <g className="text-slate-500 text-[8px] font-mono">
                 <text x="16" y="10" textAnchor="end">{currency} {shortAmount(maxAmount)}</text>
                 <text x="16" y="60" textAnchor="end">{currency} {shortAmount(maxAmount / 2)}</text>
                 <text x="16" y="110" textAnchor="end">{currency} 0</text>
                 {receipts.map((r, i) => (
                   <text key={r.date} x={[5, 70, 140, 210, 280, 345, 390].at(i) ?? pointX(i)} y="130">
                     {WEEKDAYS.at(new Date(`${r.date}T00:00:00Z`).getUTCDay())}
                   </text>
                 ))}
                 <line x1="20" y1="10" x2="400" y2="10" stroke="#1E293B" strokeWidth="1" strokeDasharray="3 3" />
                 <line x1="20" y1="60" x2="400" y2="60" stroke="#1E293B" strokeWidth="1" strokeDasharray="3 3" />
                 <line x1="20" y1="110" x2="400" y2="110" stroke="#1E293B" strokeWidth="1" strokeDasharray="3 3" />
              </g>
              {/* Glowing trend curve */}
              <path d={areaPath} fill="url(#colorRevenueDark)"/>
              <path d={linePath} fill="none" stroke="var(--color-semantic-positive)" strokeWidth="3" filter="url(#chartGlow)" strokeLinecap="round" strokeLinejoin="round"/>
              <path d={linePath} fill="none" stroke="var(--color-semantic-positive)" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round"/>

              <circle cx={last.x} cy={last.y} r="5" fill="var(--color-semantic-positive)" stroke="#FFFFFF" strokeWidth="2.5" className="animate-pulse" />
              <g transform={`translate(${Math.min(last.x - 30, 340)}, ${Math.max(last.y - 38, -14)})`}>
                 <rect width="60" height="24" rx="12" fill="#1E293B" stroke="var(--color-semantic-positive)" strokeWidth="1" />
                 <text x="30" y="15" fill="var(--color-semantic-positive)" fontSize="9" fontWeight="black" textAnchor="middle">{hasFinancialEvidence ? `${currency} ${shortAmount(lastAmount)}` : 'Audit Lock'}</text>
                 <polygon points="30,24 26,28 34,28" fill="#1E293B" transform="rotate(180 30 26)" />
              </g>
           </svg>
        </div>
      </div>

    </div>
  );
};
