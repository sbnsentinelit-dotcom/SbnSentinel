import { OrganizationProfile } from './OrganizationProfile';
import Link from 'next/link';
import { fetchWithAuth } from '@/utils/fetchWithAuth';
import React, { useState, useEffect } from 'react';
import {
  Building2, Users, Activity, DollarSign, BrainCircuit,
  Settings, Server, Search, CheckCircle2, XCircle, MoreVertical,
  LogOut, ShieldCheck, Mail, Calendar, Menu, X
} from 'lucide-react';
import { Button } from '@/components/UI/Button';

interface SuperAdminProps {
  canReadInvoices?: boolean;
  onLogout: () => void;
  user: any;
}

function DirectorySelect({label,value,options,onChange}: {
  label: string; value: string; options: [string,string][]; onChange: (value: string) => void;
}) {
  return <select aria-label={label} value={value} onChange={e => onChange(e.target.value)}
    className="rounded-2xl border border-white/10 bg-[var(--color-surface)] px-3 py-2">
    {options.map(([id,text]) => <option key={id} value={id}>{text}</option>)}
  </select>;
}

export const SuperAdminPanel: React.FC<SuperAdminProps> = ({ onLogout, user, canReadInvoices = false }) => {
  const [activeTab, setActiveTab] = useState('overview');
  const [stats, setStats] = useState<any>(null);
  const [financeOrg, setFinanceOrg] = useState('');
  const [revenue, setRevenue] = useState<string | null>(null);
  useEffect(() => {
    let active = true;
    setRevenue(null);
    if (financeOrg) fetchWithAuth('/api/v1/super-admin/stats?org_id=' + encodeURIComponent(financeOrg))
      .then(r => r.json()).then(data => { if (active) setRevenue(data.platform_revenue_formatted); })
      .catch(() => { if (active) setRevenue(null); });
    return () => { active = false; };
  }, [financeOrg]);
  type InvoiceRow = { id: string; date: string | null; amount: number; currency: string; status: string };
  const [invoiceResult, setInvoiceResult] = useState<{ org: string; rows?: InvoiceRow[] } | null>(null);
  useEffect(() => {
    let active = true;
    setInvoiceResult(null);
    if (activeTab === 'billing' && financeOrg && canReadInvoices) {
      fetchWithAuth('/api/v1/billing/invoices?org_id=' + encodeURIComponent(financeOrg))
        .then(async res => {
          if (!res.ok) throw new Error();
          const rows: InvoiceRow[] = await res.json();
          if (active) setInvoiceResult({ org: financeOrg, rows });
        }).catch(() => { if (active) setInvoiceResult({ org: financeOrg }); });
    }
    return () => { active = false; };
  }, [financeOrg, activeTab, canReadInvoices]);
  const [clinics, setClinics] = useState<any[]>([]);
  const financeSelector = <label className="mt-2 inline-flex max-w-full flex-wrap items-center gap-2 rounded-[16px] border border-white/10 bg-white/5 px-3 py-2 text-xs font-bold text-white">
    <Building2 aria-hidden="true" className="h-4 w-4 shrink-0 text-white/70" />Financial organization
    <select value={financeOrg} onChange={e => { setRevenue(null); setFinanceOrg(e.target.value); }} className="min-w-0 max-w-full cursor-pointer bg-transparent focus-visible:outline-2">
      <option className="bg-[var(--color-surface)]" value="">Select organization</option>{clinics.map(c => <option className="bg-[var(--color-surface)]" key={c.id} value={c.id}>{c.name}</option>)}
    </select>
  </label>;
  const [usersList, setUsersList] = useState<any[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  // Each part of the panel loads on its own: one failing request shows its own error and never
  // empties the other lists.
  const [loadErrors, setLoadErrors] = useState<Record<string, string>>({});
  const noteError = (part: string, e: any) => setLoadErrors(prev => ({ ...prev, [part]: e?.message || 'could not be loaded' }));
  const [profile, setProfile] = useState<{id?: string} | null>(null);
  const [orgMsg, setOrgMsg] = useState('');
  const [loadingOrgs, setLoadingOrgs] = useState(true);
  const [directoryVersion, setDirectoryVersion] = useState(0);
  const [search, setSearch] = useState('');
  const [filterStatus, setFilterStatus] = useState('');
  const [country, setCountry] = useState('');
  const [sort, setSort] = useState('name');
  const [changingId, setChangingId] = useState('');
  const [restore, setRestore] = useState<{id: string; name: string; reason: string} | null>(null);
  const [maintenanceMode, setMaintenanceMode] = useState(false);
  const [auditLogs, setAuditLogs] = useState<any[]>([]);
  const [isMobileMenuOpen, setIsMobileMenuOpen] = useState(false);
  const [pendingApprovals, setPendingApprovals] = useState<any[]>([]);
  const [pasmeHealth, setPasmeHealth] = useState<any>(null);
  const [pasmeRules, setPasmeRules] = useState<any[]>([]);

  // Fetch Super Admin Stats
  useEffect(() => {
    const fetchData = async () => {
      const load = async (part: string, path: string, apply: (data: any) => void) => {
        try {
          const res = await fetchWithAuth(`${process.env.NEXT_PUBLIC_BACKEND_URL}${path}`);
          apply(await res.json());
        } catch (e) {
          console.error(`Failed to load ${part}`, e);
          noteError(part, e);
        }
      };
      await Promise.all([
        load('stats', '/api/v1/super-admin/stats', setStats),
        load('users', '/api/v1/super-admin/users', setUsersList),
        load('approvals', '/api/v1/super-admin/pending-approvals', setPendingApprovals),
        load('audit', '/api/v1/super-admin/audit-logs', setAuditLogs),
        load('health', '/api/v1/pasme/health', (h) => { setPasmeHealth(h); setMaintenanceMode(h.maintenance_mode); }),
        load('rules', '/api/v1/pasme/rules', setPasmeRules),
      ]);
      setIsLoading(false);
    };
    fetchData();


  }, []);

  useEffect(() => {
    let active = true;
    setLoadingOrgs(true);
    setLoadErrors(old => ({ ...old, tenants: '' }));
    fetchWithAuth('/api/v1/organizations').then(r => r.json()).then(rows => {
      if (active) setClinics(rows);
    }).catch(e => { if (active) noteError('tenants', e); })
      .finally(() => { if (active) setLoadingOrgs(false); });
    return () => { active = false; };
  }, [directoryVersion]);

  const directory = clinics.filter(o =>
    (!filterStatus || o.status === filterStatus) && (!country || o.country === country) &&
    [o.name, o.organization_code].some(v => (v || '').toLowerCase().includes(search.trim().toLowerCase()))
  ).sort((a,b) => {
    const key = sort.endsWith('created') ? 'created_at' : 'name';
    const order = (a[key] || '').localeCompare(b[key] || '') || a.id.localeCompare(b.id);
    return sort.startsWith('-') ? -order : order;
  });

  const toggleUserStatus = async (userId: number) => {
    try {
      const res = await fetchWithAuth(`${process.env.NEXT_PUBLIC_BACKEND_URL}/api/v1/super-admin/users/${userId}/toggle`, {
        method: 'PATCH'
      });
      if (res.ok) {
        const updatedUser = await res.json();
        setUsersList(usersList.map(u => u.id === updatedUser.id ? { ...u, is_active: updatedUser.is_active } : u));
      }
    } catch (e) {
      console.error(e);
    }
  };

  const changeStatus = async (id: string, action: string, reason?: string) => {
    if (changingId) return;
    setChangingId(id); setOrgMsg('');
    try {
      const response = await fetchWithAuth('/api/v1/organizations/' + encodeURIComponent(id) + '/' + action, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(reason ? { reason } : {}),
      });
      const updated = await response.json();
      setClinics(rows => rows.map(row => row.id === id ? updated : row));
      setRestore(null);
    } catch (e) { setOrgMsg(e instanceof Error ? e.message : 'Status could not be saved.'); }
    finally { setChangingId(''); }
  };

  const togglePasmeRule = async (ruleId: string) => {
    try {
      const res = await fetchWithAuth(`${process.env.NEXT_PUBLIC_BACKEND_URL}/api/v1/pasme/rules/${ruleId}/toggle`, {
        method: 'PATCH'
      });
      if (res.ok) {
        const updated = await res.json();
        setPasmeRules(pasmeRules.map(r => r.rule_id === updated.rule_id ? { ...r, is_active: updated.is_active } : r));
      }
    } catch (e) {
      console.error(e);
    }
  };

  const togglePasmeMaintenance = async () => {
    try {
      const res = await fetchWithAuth(`${process.env.NEXT_PUBLIC_BACKEND_URL}/api/v1/pasme/maintenance/toggle`, {
        method: 'POST'
      });
      if (res.ok) {
        const updated = await res.json();
        setMaintenanceMode(updated.maintenance_mode);
        if (pasmeHealth) {
          setPasmeHealth({ ...pasmeHealth, maintenance_mode: updated.maintenance_mode, status: updated.maintenance_mode ? 'maintenance' : 'healthy' });
        }
      }
    } catch (e) {
      console.error(e);
    }
  };

  return (
    <div className="flex h-screen bg-[var(--color-surface)] text-white font-sans overflow-hidden w-full absolute inset-0 p-3 gap-3">

      {/* Mobile Sidebar Overlay */}
      {isMobileMenuOpen && (
        <div
          className="fixed inset-0 bg-gray-900/50 backdrop-blur-sm z-[55] md:hidden"
          onClick={() => setIsMobileMenuOpen(false)}
        ></div>
      )}

      {/* Admin Sidebar */}
      <aside className={`w-[260px] bg-gradient-to-br from-[var(--color-surface-raised)] to-[var(--color-surface)] shadow-[0_20px_60px_rgba(46,16,85,0.3)] rounded-[24px] text-white border border-white/10 flex flex-col fixed md:relative z-[60] h-full transition-transform duration-300 ease-in-out shrink-0 ${isMobileMenuOpen ? 'translate-x-0' : '-translate-x-[300px] md:translate-x-0'}`}>
        <div className="p-6 pb-5 border-b border-white/10 flex items-center justify-between">
          <div className="flex flex-wrap items-center gap-2 sm:gap-3 w-full md:w-auto">
            <div className="w-10 h-10 rounded-[16px] bg-white/10 border border-white/10 flex items-center justify-center font-black text-xl shadow-lg">
              S
            </div>
            <div>
              <h1 className="text-sm font-black tracking-tight leading-none">Super Admin</h1>
              <p className="text-[9px] text-[var(--color-accent)] tracking-[0.2em] uppercase font-black mt-1.5 flex items-center gap-1.5">
                SaaS Control <span className="w-1.5 h-1.5 bg-[var(--color-semantic-positive)] rounded-full animate-pulse shadow-[0_0_8px_var(--color-semantic-positive)]"></span>
              </p>
            </div>
          </div>
          <button onClick={() => setIsMobileMenuOpen(false)} className="md:hidden text-white/50 hover:text-white">
            <X className="w-5 h-5" />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto px-4 py-6 space-y-1">
          <p className="text-[9px] font-black text-white/60 uppercase tracking-[0.2em] mb-3 px-4">Platform</p>
          <button onClick={() => { setActiveTab('overview'); setIsMobileMenuOpen(false); }} className={`w-full flex items-center gap-3 px-4 py-3 rounded-2xl text-sm font-bold transition-all ${activeTab === 'overview' ? 'bg-white/10 border-l-4 border-emerald-500 text-white font-extrabold shadow-lg' : 'text-white/60 hover:text-white hover:bg-white/10 transition-colors cursor-pointer'}`}>
            <Activity className="w-4 h-4" /> Overview
          </button>
          <button onClick={() => { setActiveTab('clinics'); setIsMobileMenuOpen(false); }} className={`w-full flex items-center gap-3 px-4 py-3 rounded-2xl text-sm font-bold transition-all ${activeTab === 'clinics' ? 'bg-white/10 border-l-4 border-emerald-500 text-white font-extrabold shadow-lg' : 'text-white/60 hover:text-white hover:bg-white/10 transition-colors cursor-pointer'}`}>
            <Building2 className="w-4 h-4" /> Clinics (Tenants)
          </button>
          <button onClick={() => { setActiveTab('approvals'); setIsMobileMenuOpen(false); }} className={`w-full flex items-center justify-between px-4 py-3 rounded-2xl text-sm font-bold transition-all ${activeTab === 'approvals' ? 'bg-white/10 border-l-4 border-emerald-500 text-white font-extrabold shadow-lg' : 'text-white/60 hover:text-white hover:bg-white/10 transition-colors cursor-pointer'}`}>
            <div className="flex flex-wrap items-center gap-2 sm:gap-3 w-full md:w-auto">
              <CheckCircle2 className="w-4 h-4" /> Pending Approvals
            </div>
            {pendingApprovals.length > 0 && (
              <span className="bg-rose-500 text-white text-[10px] font-black px-2 py-0.5 rounded-full">{pendingApprovals.length}</span>
            )}
          </button>
          <button onClick={() => { setActiveTab('users'); setIsMobileMenuOpen(false); }} className={`w-full flex items-center gap-3 px-4 py-3 rounded-2xl text-sm font-bold transition-all ${activeTab === 'users' ? 'bg-white/10 border-l-4 border-emerald-500 text-white font-extrabold shadow-lg' : 'text-white/60 hover:text-white hover:bg-white/10 transition-colors cursor-pointer'}`}>
            <Users className="w-4 h-4" /> Platform Users
          </button>
          <button onClick={() => { setActiveTab('billing'); setIsMobileMenuOpen(false); }} className={`w-full flex items-center gap-3 px-4 py-3 rounded-2xl text-sm font-bold transition-all ${activeTab === 'billing' ? 'bg-white/10 border-l-4 border-emerald-500 text-white font-extrabold shadow-lg' : 'text-white/60 hover:text-white hover:bg-white/10 transition-colors cursor-pointer'}`}>
            <DollarSign className="w-4 h-4" /> Subscriptions & Revenue
          </button>

          <p className="text-[9px] font-black text-white/60 uppercase tracking-[0.2em] mb-3 px-4 mt-8">System</p>
          <button onClick={() => { setActiveTab('ai-usage'); setIsMobileMenuOpen(false); }} className={`w-full flex items-center gap-3 px-4 py-3 rounded-2xl text-sm font-bold transition-all ${activeTab === 'ai-usage' ? 'bg-white/10 border-l-4 border-emerald-500 text-white font-extrabold shadow-lg' : 'text-white/60 hover:text-white hover:bg-white/10 transition-colors cursor-pointer'}`}>
            <BrainCircuit className="w-4 h-4" /> AI Costs & Usage
          </button>
          <button onClick={() => { setActiveTab('settings'); setIsMobileMenuOpen(false); }} className={`w-full flex items-center gap-3 px-4 py-3 rounded-2xl text-sm font-bold transition-all ${activeTab === 'settings' ? 'bg-white/10 border-l-4 border-emerald-500 text-white font-extrabold shadow-lg' : 'text-white/60 hover:text-white hover:bg-white/10 transition-colors cursor-pointer'}`}>
            <Server className="w-4 h-4" /> Infrastructure Settings
          </button>
          <button onClick={() => { setActiveTab('audit-logs'); setIsMobileMenuOpen(false); }} className={`w-full flex items-center gap-3 px-4 py-3 rounded-2xl text-sm font-bold transition-all ${activeTab === 'audit-logs' ? 'bg-white/10 border-l-4 border-emerald-500 text-white font-extrabold shadow-lg' : 'text-white/60 hover:text-white hover:bg-white/10 transition-colors cursor-pointer'}`}>
            <ShieldCheck className="w-4 h-4" /> Platform Audit Logs
          </button>
          <button onClick={() => { setActiveTab('conformance'); setIsMobileMenuOpen(false); }} className={`w-full flex items-center gap-3 px-4 py-3 rounded-2xl text-sm font-bold transition-all ${activeTab === 'conformance' ? 'bg-white/10 border-l-4 border-emerald-500 text-white font-extrabold shadow-lg' : 'text-white/60 hover:text-white hover:bg-white/10 transition-colors cursor-pointer'}`}>
            <ShieldCheck className="w-4 h-4 text-emerald-400" /> SESR Conformance
          </button>
        </div>

        <div className="p-4 border-t border-white/10">
          <Link href="/dashboard?view=finance" className="block px-4 py-3 text-sm font-bold">
            Financial reports &amp; billing
          </Link>
          <button onClick={onLogout} className="w-full flex items-center gap-3 px-4 py-3 rounded-2xl text-sm font-bold text-rose-500 hover:bg-rose-500/10 transition-colors">
            <LogOut className="w-4 h-4" /> Sign Out
          </button>
        </div>
      </aside>

      {/* Main Content */}
      <main className="flex-1 flex flex-col relative overflow-hidden bg-white/5 backdrop-blur-3xl rounded-[24px] border border-white/10 premium-shadow">
        {/* Header */}
        <header className="h-20 flex items-center justify-between px-4 md:px-8 bg-transparent border-b border-white/10 z-10 shrink-0">
          <div className="flex flex-wrap items-center gap-2 sm:gap-3 w-full md:w-auto">
            <button onClick={() => setIsMobileMenuOpen(true)} className="md:hidden text-white/60 hover:text-white">
              <Menu className="w-6 h-6" />
            </button>
            <h2 className="text-xl font-extrabold text-white capitalize hidden sm:block">
              {activeTab.replace('-', ' ')}
            </h2>
          </div>
          <div className="flex items-center gap-2 md:gap-4">
            <div className="hidden sm:flex items-center gap-2 bg-white/5 px-3 py-1.5 rounded-lg border border-white/10">
              <ShieldCheck className="w-4 h-4 text-emerald-400" />
              <span className="text-xs font-bold text-white/60">Super Admin Mode</span>
            </div>
            <div className="flex items-center gap-3 ml-0 md:ml-4">
              <div className="w-8 h-8 rounded-full bg-white/10 border border-white/10 flex items-center justify-center text-white font-bold text-xs shadow-md">
                SA
              </div>
              <div>
                <p className="text-sm font-bold text-white">{user?.full_name || 'System Admin'}</p>
                <p className="text-[10px] text-white/70 font-medium">{user?.email}</p>
              </div>
            </div>
          </div>
        </header>

        {/* Scrollable Area */}
        <div className="flex-1 overflow-auto p-8 relative z-0 custom-scrollbar">

          {/* Overview Tab */}
          {activeTab === 'overview' && isLoading && <p role="status">Loading overview…</p>}
          {activeTab === 'overview' && !isLoading && (
            <div className="space-y-8 animate-in fade-in duration-500 max-w-[1400px] mx-auto">
              <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-6">
                <div className="bg-gradient-to-br from-[var(--color-surface-raised)] to-[var(--color-surface)] p-6 rounded-2xl border border-white/10 border border-white/10 shadow-sm">
                  <div className="w-10 h-10 rounded-2xl bg-blue-500/20 text-blue-400 flex items-center justify-center mb-4">
                    <Building2 className="w-5 h-5" />
                  </div>
                  <p className="text-xs text-white/60 font-bold uppercase tracking-wider">Total Clinics</p>
                  <p className="text-3xl font-black text-white mt-1">{(stats?.total_clinics || 0)}</p>
                </div>
                <div className="bg-gradient-to-br from-[var(--color-surface-raised)] to-[var(--color-surface)] p-6 rounded-2xl border border-white/10 border border-white/10 shadow-sm">
                  <div className="w-10 h-10 rounded-2xl bg-[var(--color-surface-raised)]/20 text-[var(--color-accent)] flex items-center justify-center mb-4">
                    <Users className="w-5 h-5" />
                  </div>
                  <p className="text-xs text-white/60 font-bold uppercase tracking-wider">Active Users</p>
                  <p className="text-3xl font-black text-white mt-1">{(stats?.active_users || 0)}</p>
                </div>
                <div className="bg-gradient-to-br from-[var(--color-surface-raised)] to-[var(--color-surface)] p-6 rounded-2xl border border-white/10 border border-white/10 shadow-sm">
                  <div className="w-10 h-10 rounded-2xl bg-emerald-500/20 text-emerald-400 flex items-center justify-center mb-4">
                    <DollarSign className="w-5 h-5" />
                  </div>
                  <p className="text-xs text-white/60 font-bold uppercase tracking-wider">Platform Revenue MRR</p>
                  <p className="text-3xl font-black text-white mt-1">{revenue ?? (financeOrg ? 'Unavailable' : 'Select organization')}</p>{financeSelector}
                </div>
                <div className="bg-gradient-to-br from-[var(--color-surface-raised)] to-[var(--color-surface)] p-6 rounded-2xl border border-white/10 border border-white/10 shadow-sm">
                  <div className="w-10 h-10 rounded-2xl bg-purple-500/20 text-purple-400 flex items-center justify-center mb-4">
                    <BrainCircuit className="w-5 h-5" />
                  </div>
                  <p className="text-xs text-white/60 font-bold uppercase tracking-wider">AI Tokens Today</p>
                  <p className="text-3xl font-black text-white mt-1">{(stats?.ai_token_usage_today || '0')}</p>
                </div>
              </div>

              <div className="grid grid-cols-1 lg:grid-cols-2 gap-8">
                <div className="bg-gradient-to-br from-[var(--color-surface-raised)] to-[var(--color-surface)] border border-white/10 rounded-2xl p-6 shadow-sm">
                  <h3 className="text-base font-bold text-white mb-6">Recent Clinic Activity</h3>
                  <div className="space-y-4">
                    {clinics.slice(0, 5).map((clinic, i) => (
                      <div key={i} className="flex items-center justify-between p-4 border border-white/10 rounded-2xl hover:bg-white/10 transition-colors cursor-pointer transition-colors">
                        <div className="flex items-center gap-4">
                          <div className="w-10 h-10 rounded-lg bg-white/10 flex items-center justify-center font-bold text-white/70">
                            {clinic.name.charAt(0)}
                          </div>
                          <div>
                            <p className="text-sm font-bold text-white">{clinic.name}</p>
                            <p className="text-xs text-white/60">{clinic.usersCount} users • {clinic.plan} Plan</p>
                          </div>
                        </div>
                        <span className="px-3 py-1 bg-emerald-500/20 text-emerald-400 text-[10px] font-bold rounded-full uppercase tracking-wider">
                          Active
                        </span>
                      </div>
                    ))}
                  </div>
                </div>

                <div className="bg-gradient-to-br from-[var(--color-surface-raised)] to-[var(--color-surface)] rounded-2xl p-6 shadow-lg relative overflow-hidden">
                  <div className="absolute top-0 right-0 w-64 h-64 bg-[var(--color-surface-raised)]/20 rounded-full blur-[80px]"></div>
                  <h3 className="text-base font-bold text-white mb-6 flex items-center gap-2">
                    <Server className="w-5 h-5 text-indigo-400" /> System Health
                  </h3>

                  <div className="space-y-6 relative z-10">
                    {/* Only measured values are shown; nothing measures storage or the AI quota yet. */}
                    {([
                      { label: 'Database Storage', value: null as number | null, bar: 'bg-[var(--color-surface-raised)]' },
                      { label: 'OpenAI API Quota', value: null as number | null, bar: 'bg-emerald-500' },
                      { label: 'Server CPU Usage', value: (typeof pasmeHealth?.metrics?.cpu_percent === 'number' ? pasmeHealth.metrics.cpu_percent : null) as number | null, bar: 'bg-blue-500' },
                    ]).map(item => (
                      <div key={item.label}>
                        <div className="flex justify-between text-sm mb-2">
                          <span className="text-white/50 font-medium">{item.label}</span>
                          <span className={item.value === null ? 'text-white/50 font-bold' : 'text-white font-bold'}>
                            {item.value === null ? 'Not measured' : `${Math.round(item.value)}%`}
                          </span>
                        </div>
                        <div className="w-full bg-white/10 rounded-full h-2">
                          <div className={`${item.bar} h-2 rounded-full`} style={{ width: `${item.value === null ? 0 : Math.min(100, Math.max(0, item.value))}%` }}></div>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              </div>
            </div>
          )}

          {/* Users Tab */}
          {activeTab === 'users' && (
            <div className="bg-white/5 border border-white/10 rounded-2xl shadow-sm animate-in fade-in max-w-[1400px] mx-auto">
              <div className="p-6 border-b border-white/10 flex items-center justify-between">
                <h3 className="text-base font-bold text-white">All Platform Users</h3>
                <div className="flex gap-3">
                  <div className="relative">
                    <Search className="w-4 h-4 text-white/50 absolute left-3 top-1/2 -translate-y-1/2" />
                    <input type="text" placeholder="Search users..." className="pl-9 pr-4 py-2 bg-white/5 border border-white/10 rounded-lg text-sm focus:outline-none focus:border-[var(--color-surface-raised)]" />
                  </div>
                </div>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-left border-collapse">
                  <thead>
                    <tr className="bg-white/10 text-[11px] uppercase tracking-wider text-white/60 font-bold">
                      <th className="p-4 border-b border-white/10">User</th>
                      <th className="p-4 border-b border-white/10">Clinic / Tenant</th>
                      <th className="p-4 border-b border-white/10">Role</th>
                      <th className="p-4 border-b border-white/10">Status</th>
                      <th className="p-4 border-b border-white/10 text-right">Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {usersList.map((u, i) => (
                      <tr key={i} className="hover:bg-white/10 transition-colors cursor-pointer border-b border-white/10 last:border-0">
                        <td className="p-4">
                          <div>
                            <p className="text-sm font-bold text-white">{u.full_name}</p>
                            <p className="text-xs text-white/60">{u.email}</p>
                          </div>
                        </td>
                        <td className="p-4 text-sm font-medium text-white/70">{u.clinic}</td>
                        <td className="p-4">
                          <span className={`px-2.5 py-1 text-[10px] font-bold rounded-full uppercase tracking-wider ${u.role === 'super_admin' ? 'bg-[var(--color-surface-raised)]/20 text-white' :
                              u.role === 'clinic_admin' ? 'bg-purple-500/20 text-purple-400' :
                                'bg-blue-500/20 text-blue-400'
                            }`}>
                            {u.role.replace('_', ' ')}
                          </span>
                        </td>
                        <td className="p-4">
                          {u.is_active ? (
                            <span className="flex items-center gap-1.5 text-xs font-bold text-emerald-600">
                              <CheckCircle2 className="w-4 h-4" /> Active
                            </span>
                          ) : (
                            <span className="flex items-center gap-1.5 text-xs font-bold text-rose-500">
                              <XCircle className="w-4 h-4" /> Suspended
                            </span>
                          )}
                        </td>
                        <td className="p-4 text-right">
                          <button
                            onClick={() => toggleUserStatus(u.id)}
                            disabled={u.role === 'super_admin'}
                            className="text-xs font-bold text-[var(--color-accent)] hover:text-indigo-400 disabled:opacity-30 disabled:cursor-not-allowed"
                          >
                            {u.is_active ? 'Suspend' : 'Activate'}
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {/* Clinics Tab */}
          {activeTab === 'clinics' && (
            <div className="bg-white/5 border border-white/10 rounded-2xl shadow-sm animate-in fade-in max-w-[1400px] mx-auto">
              <div className="p-6 border-b border-white/10 flex justify-between items-center">
                <div>
                  <h3 className="text-base font-bold text-white">Registered organizations</h3>
                  <p className="text-sm text-white/60 mt-1">Manage organization profiles and access.</p>
                </div>
                <Button onClick={() => setProfile({})} variant="secondary" className="shadow-sm">
                  + Add organization
                </Button>
              </div>

              <div className="flex flex-wrap items-center gap-3 p-4 border-b border-white/10 text-sm">
                <input aria-label="Search organizations" className="rounded-2xl border border-white/10 bg-white/5 px-4 py-2" placeholder="Search name or code" value={search} onChange={e => setSearch(e.target.value)} />
                <DirectorySelect label="Status" value={filterStatus} onChange={setFilterStatus}
                  options={[['','All statuses'],['Draft','Draft'],['Active','Active'],['Suspended','Suspended'],['Archived','Archived']]} />
                <DirectorySelect label="Country" value={country} onChange={setCountry}
                  options={[['','All countries'],['AE','United Arab Emirates'],['GB','United Kingdom'],['US','United States']]} />
                <DirectorySelect label="Sort" value={sort} onChange={setSort}
                  options={[['name','Name A–Z'],['-name','Name Z–A'],['-created','Newest first'],['created','Oldest first']]} />
              </div>
              {orgMsg && <p role="alert" className="m-4 text-rose-300">{orgMsg}</p>}
              {loadingOrgs ? <p role="status" className="p-6">Loading organizations…</p> : loadErrors.tenants ?
                <div role="alert" className="p-6 text-rose-300">{loadErrors.tenants} <Button onClick={() => setDirectoryVersion(v => v+1)}>Retry</Button></div> :
                !directory.length ? <div className="p-12 text-center text-white/60">{clinics.length ? 'No matching organizations.' : 'No organizations registered yet.'}</div> :
                <div className="overflow-x-auto"><table className="w-full text-left border-collapse">
                  <thead><tr className="bg-white/10 text-[11px] uppercase tracking-wider text-white/60 font-bold">
                    {['Organization name','Owner','Country','Clinics','Users','Created','Status','Actions'].map(label =>
                      <th key={label} className="p-4 border-b border-white/10">{label}</th>)}
                  </tr></thead>
                  <tbody>{directory.map(o => <tr key={o.id} className="hover:bg-white/10 transition-colors border-b border-white/10 last:border-0 text-sm">
                    <td className="p-4 font-bold"><button onClick={() => setProfile({id:o.id})} className="hover:underline">{o.name}</button></td>
                    <td className="p-4">{usersList.find(u => u.org_id === o.id && u.role === 'Organization Administrator')?.full_name || (loadErrors.users ? 'Unavailable' : '—')}</td>
                    <td className="p-4">{o.country || '—'}</td><td className="p-4">{o.clinics}</td><td className="p-4">{o.users}</td>
                    <td className="p-4">{o.created_at ? new Date(o.created_at).toLocaleDateString() : '—'}</td>
                    <td className="p-4"><span className={'px-2.5 py-1 rounded-full text-xs font-bold ' + (o.status === 'Active' ? 'bg-emerald-500/20 text-emerald-400' : 'bg-white/10 text-white/70')}>{o.status}</span></td>
                    <td className="p-4"><div className="flex gap-2">
                      <Button size="sm" variant="secondary" aria-label={(o.status === 'Archived' ? 'View ' : 'Edit ') + o.name} onClick={() => setProfile({id:o.id})}>{o.status === 'Archived' ? 'View' : 'Edit'}</Button>
                      {(o.status === 'Draft' || o.status === 'Suspended') && <Button size="sm" variant="secondary" disabled={!!changingId}
                        onClick={() => { if (window.confirm('Archive ' + o.name + '? Business records will become read-only.')) void changeStatus(o.id,'archive'); }}>Archive</Button>}
                      {o.status === 'Archived' && <Button size="sm" variant="secondary" disabled={!!changingId}
                        onClick={() => {setOrgMsg(''); setRestore({id:o.id,name:o.name,reason:''});}}>Restore</Button>}
                      {o.status !== 'Archived' && <Button size="sm" variant="secondary" disabled={!!changingId}
                        onClick={() => changeStatus(o.id,o.status === 'Active' ? 'suspend' : 'activate')}>{o.status === 'Active' ? 'Suspend' : 'Activate'}</Button>}
                    </div></td>
                  </tr>)}</tbody>
                </table></div>}
            </div>
          )}

          {/* Approvals Tab */}
          {activeTab === 'approvals' && (
            <div className="bg-white/5 border border-white/10 rounded-2xl shadow-sm animate-in fade-in max-w-[1400px] mx-auto">
              <div className="p-6 border-b border-white/10">
                <h3 className="text-base font-bold text-white">Pending Clinic Registrations</h3>
                <p className="text-sm text-white/60 mt-1">Review full clinic and doctor details before approving access to the platform.</p>
                <p className="text-xs font-bold text-amber-300 mt-2">Not in V1: clinic self-registration and its approval are not part of this release. Organizations are created by the Platform Administrator.</p>
              </div>

              {pendingApprovals.length === 0 ? (
                <div className="p-12 text-center text-white/60 font-medium">
                  <CheckCircle2 className="w-12 h-12 mx-auto mb-4 text-emerald-300" />
                  <p>All caught up! No pending registrations.</p>
                </div>
              ) : (
                <div className="space-y-4 p-6 bg-white/5">
                  {pendingApprovals.map((req) => (
                    <div key={req.id} className="bg-gradient-to-br from-[var(--color-surface-raised)] to-[var(--color-surface)] border border-white/10 rounded-2xl p-6 shadow-sm relative overflow-hidden group">
                      <div className="absolute top-0 left-0 w-1 h-full bg-orange-400"></div>
                      <div className="flex justify-between items-start mb-6">
                        <div className="flex gap-4">
                          <div className="w-12 h-12 rounded-xl bg-orange-500/20 text-orange-400 flex items-center justify-center font-bold shadow-sm">
                            {req.name.charAt(0)}
                          </div>
                          <div>
                            <h4 className="text-lg font-black text-white">{req.name}</h4>
                            <p className="text-sm font-bold text-white/60">{req.owner} • {req.email}</p>
                            <span className="inline-block mt-2 px-2.5 py-0.5 bg-orange-500/20 text-orange-400 text-[10px] font-black rounded-full uppercase tracking-wider">
                              Awaiting Approval • {req.date}
                            </span>
                          </div>
                        </div>
                        <div className="flex gap-2">
                          <Button
                            disabled
                            title="Not in V1"
                            variant="ghost"
                            className="text-rose-600 opacity-50 cursor-not-allowed"
                          >
                            Reject
                          </Button>
                          <Button
                            disabled
                            title="Not in V1"
                            variant="secondary"
                            className="shadow-sm opacity-50 cursor-not-allowed"
                          >
                            Approve & Provision
                          </Button>
                        </div>
                      </div>
                      <div className="grid grid-cols-2 md:grid-cols-4 gap-6 pt-4 border-t border-white/10">
                        <div>
                          <p className="text-[10px] uppercase font-black tracking-wider text-white/50 mb-1">Medical License</p>
                          <p className="text-sm font-bold text-white">{req.license}</p>
                        </div>
                        <div>
                          <p className="text-[10px] uppercase font-black tracking-wider text-white/50 mb-1">NPI Number</p>
                          <p className="text-sm font-bold text-white">{req.npi}</p>
                        </div>
                        <div>
                          <p className="text-[10px] uppercase font-black tracking-wider text-white/50 mb-1">Specialty</p>
                          <p className="text-sm font-bold text-white">{req.specialty}</p>
                        </div>
                        <div>
                          <p className="text-[10px] uppercase font-black tracking-wider text-white/50 mb-1">Phone Contact</p>
                          <p className="text-sm font-bold text-white">{req.phone}</p>
                        </div>
                        <div className="col-span-2 md:col-span-4">
                          <p className="text-[10px] uppercase font-black tracking-wider text-white/50 mb-1">Registered Address</p>
                          <p className="text-sm font-bold text-white">{req.address}</p>
                        </div>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {/* Billing Tab */}
          {activeTab === 'billing' && (
            <div className="bg-white/5 border border-white/10 rounded-2xl shadow-sm animate-in fade-in max-w-[1400px] mx-auto p-6">
              <h3 className="text-base font-bold text-white mb-6">Subscription & Revenue Management</h3>
              <div className="grid grid-cols-1 md:grid-cols-3 gap-6 mb-8">
                <div className="p-5 bg-gradient-to-br from-gray-900 to-gray-800 rounded-2xl text-white shadow-lg">
                  <p className="text-white/50 text-xs font-bold uppercase tracking-wider mb-1">Stripe MRR</p>
                  <p className="text-3xl font-black">{revenue ?? (financeOrg ? 'Unavailable' : 'Select organization')}</p>{financeSelector}
                </div>
                <div className="p-5 border border-white/10 rounded-2xl">
                  <p className="text-white/60 text-xs font-bold uppercase tracking-wider mb-1">Pending Payouts</p>
                  <p className="text-3xl font-black text-white">$1,240.00</p>
                </div>
                <div className="p-5 border border-white/10 rounded-2xl">
                  <p className="text-white/60 text-xs font-bold uppercase tracking-wider mb-1">Failed Payments</p>
                  <p className="text-3xl font-black text-rose-500">0</p>
                </div>
              </div>
              {canReadInvoices && <>
                <h4 className="text-sm font-bold text-white mb-4">Recent Invoices</h4>
                <div className="space-y-3">
                  {!financeOrg ? <p>Select an organization to view its invoices.</p>
                    : invoiceResult?.org !== financeOrg ? <p>Loading invoices…</p>
                    : !invoiceResult.rows ? <p role="alert">Unable to load invoices.</p>
                    : invoiceResult.rows.length === 0 ? <p>No invoices for this organization.</p>
                    : invoiceResult.rows.slice(0, 3).map(invoice => (
                      <div key={invoice.id} className="flex justify-between items-center p-4 border border-white/10 rounded-2xl">
                        <div><p className="text-sm font-bold">{invoice.id}</p><p className="text-xs">{invoice.date}</p></div>
                        <div className="text-right">
                          <p>{new Intl.NumberFormat(undefined, { style: 'currency', currency: invoice.currency }).format(invoice.amount)}</p>
                          <p className="text-xs uppercase">{invoice.status}</p>
                        </div>
                      </div>
                    ))}
                </div>
              </>}
            </div>
          )}

          {/* AI Usage Tab */}
          {activeTab === 'ai-usage' && (
            <div className="bg-white/5 border border-white/10 rounded-2xl shadow-sm animate-in fade-in max-w-[1400px] mx-auto p-6">
              <h3 className="text-base font-bold text-white mb-6">OpenAI & LLM Token Usage</h3>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-6 mb-8">
                <div className="p-6 border border-[var(--color-text-primary)] bg-[var(--color-surface-raised)]/20/50 rounded-2xl">
                  <BrainCircuit className="w-8 h-8 text-[var(--color-accent)] mb-4" />
                  <p className="text-white/70 text-sm font-bold mb-1">Total Tokens Used (MTD)</p>
                  <p className="text-4xl font-black text-white">42.8M</p>
                  <p className="text-xs text-[var(--color-accent)] font-medium mt-2">Est. Cost: $428.00</p>
                </div>
                <div className="p-6 border border-emerald-100 bg-emerald-50/50 rounded-2xl">
                  <Activity className="w-8 h-8 text-emerald-600 mb-4" />
                  <p className="text-white/70 text-sm font-bold mb-1">System Efficiency</p>
                  <p className="text-4xl font-black text-white">98.4%</p>
                  <p className="text-xs text-emerald-600 font-medium mt-2">Cache Hit Ratio</p>
                </div>
              </div>
              <h4 className="text-sm font-bold text-white mb-4">Top Consumers</h4>
              <div className="space-y-3">
                {clinics.slice(0, 3).map((c, i) => (
                  <div key={i} className="flex justify-between items-center p-4 border border-white/10 rounded-2xl">
                    <span className="text-sm font-bold text-white">{c.name}</span>
                    <span className="text-sm font-medium text-white/60">{((i * 1.7) % 5 + 1).toFixed(1)}M tokens</span>
                  </div>
                ))}
                {clinics.length === 0 && <p className="text-sm text-white/60">No data available.</p>}
              </div>
            </div>
          )}

          {/* Settings Tab */}
          {activeTab === 'settings' && (
            <div className="bg-white/5 border border-white/10 rounded-2xl shadow-sm animate-in fade-in max-w-[1400px] mx-auto p-6">
              <h3 className="text-base font-bold text-white mb-6">Global Infrastructure Settings</h3>
              <div className="space-y-6 max-w-2xl">
                <p className="text-xs font-bold text-amber-300">Not in V1: Platform Name, the LLM API key and the default LLM engine are not saved in this release. These fields are read-only.</p>
                <div>
                  <label className="block text-sm font-bold text-white mb-2">Platform Name</label>
                  <input type="text" value="SBN Sentinel" readOnly disabled aria-label="Platform Name (Not in V1)" title="Not in V1" className="w-full border border-white/10 rounded-2xl px-4 py-3 text-sm focus:outline-none focus:border-[var(--color-surface-raised)] bg-white/5 opacity-50 cursor-not-allowed" />
                </div>
                <div>
                  <label className="block text-sm font-bold text-white mb-2">Master LLM API Key (OpenAI)</label>
                  <input type="text" value="" placeholder="Not configured (Not in V1)" readOnly disabled aria-label="Master LLM API Key (Not in V1)" title="Not in V1" className="w-full border border-white/10 rounded-2xl px-4 py-3 text-sm focus:outline-none focus:border-[var(--color-surface-raised)] bg-white/5 opacity-50 cursor-not-allowed" />
                </div>
                <div>
                  <label className="block text-sm font-bold text-white mb-2">Default LLM Engine</label>
                  <select disabled title="Not in V1" aria-label="Default LLM Engine (Not in V1)" className="w-full border border-white/10 rounded-2xl px-4 py-3 text-sm focus:outline-none focus:border-[var(--color-surface-raised)] bg-white/5 opacity-50 cursor-not-allowed">
                    <option className="bg-[var(--color-surface)] text-white">GPT-4o (Default)</option>
                    <option className="bg-[var(--color-surface)] text-white">Claude 3.5 Sonnet</option>
                  </select>
                </div>
                <div>
                  <label className="block text-sm font-bold text-white mb-2">Maintenance Mode</label>
                  <div className="flex flex-wrap items-center gap-2 sm:gap-3 w-full md:w-auto">
                    <div
                      onClick={togglePasmeMaintenance}
                      className={`w-12 h-6 rounded-full relative cursor-pointer transition-colors ${maintenanceMode ? 'bg-rose-500' : 'bg-[var(--color-surface-raised)]'}`}
                      role="button" tabIndex={0} onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); e.currentTarget.click(); } }} >
                      <div className={`w-5 h-5 bg-white rounded-full absolute top-0.5 shadow-sm transition-all ${maintenanceMode ? 'left-[26px]' : 'left-0.5'}`}></div>
                    </div>
                    <span className="text-sm font-bold text-white">{maintenanceMode ? 'System Offline (Updates Active)' : 'Currently Live'}</span>
                  </div>
                  <p className="text-xs text-white/60 mt-1">Stops background processing across the platform.</p>
                </div>

                <div className="pt-6 border-t border-white/10 mt-6">
                  <h4 className="text-sm font-bold text-white mb-4">Business Rules Engine</h4>
                  <div className="space-y-3">
                    {pasmeRules.map(rule => (
                      <div key={rule.rule_id} className="flex items-center justify-between p-4 bg-white/5 border border-white/10 rounded-2xl">
                        <div>
                          <p className="text-sm font-bold text-white">{rule.name} <span className="text-xs text-white/60 ml-2 font-mono">{rule.rule_id}</span></p>
                          <p className="text-xs text-white/60">{rule.description}</p>
                        </div>
                        <button
                          onClick={() => togglePasmeRule(rule.rule_id)}
                          className={`px-3 py-1.5 rounded-lg text-xs font-bold transition-colors ${rule.is_active ? 'bg-[var(--color-surface-raised)] text-white' : 'bg-white/10 text-white/60 hover:bg-white/20 hover:text-white'}`}
                        >
                          {rule.is_active ? 'Active' : 'Disabled'}
                        </button>
                      </div>
                    ))}
                  </div>
                </div>

                <div className="pt-6 border-t border-white/10 mt-6">
                  <h4 className="text-sm font-bold text-white mb-4">Platform Health Monitor</h4>
                  <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
                    <div className="p-3 bg-white/5 border border-white/10 rounded-xl">
                      <p className="text-[10px] text-white/50 uppercase font-black mb-1">CPU Usage</p>
                      <p className="text-lg font-bold text-white">{typeof pasmeHealth?.metrics?.cpu_percent === 'number' ? `${pasmeHealth.metrics.cpu_percent}%` : 'Not measured'}</p>
                    </div>
                    <div className="p-3 bg-white/5 border border-white/10 rounded-xl">
                      <p className="text-[10px] text-white/50 uppercase font-black mb-1">Memory</p>
                      <p className="text-lg font-bold text-white">{typeof pasmeHealth?.metrics?.memory_usage_mb === 'number' ? `${pasmeHealth.metrics.memory_usage_mb} MB` : 'Not measured'}</p>
                    </div>
                    <div className="p-3 bg-white/5 border border-white/10 rounded-xl">
                      <p className="text-[10px] text-white/50 uppercase font-black mb-1">DMAE Status</p>
                      <p className="text-sm font-bold text-emerald-400 capitalize">{pasmeHealth?.modules?.dmae || 'unknown'}</p>
                    </div>
                    <div className="p-3 bg-white/5 border border-white/10 rounded-xl">
                      <p className="text-[10px] text-white/50 uppercase font-black mb-1">SIAME Status</p>
                      <p className="text-sm font-bold text-emerald-400 capitalize">{pasmeHealth?.modules?.siame || 'unknown'}</p>
                    </div>
                  </div>
                </div>
              </div>
            </div>
          )}

          {/* Conformance Validation Tab */}
          {activeTab === 'conformance' && (
            <div className="bg-white/5 border border-white/10 rounded-2xl shadow-sm animate-in fade-in max-w-[1400px] mx-auto p-6">
              <h3 className="text-base font-bold text-white mb-2">SESR Architecture Conformance Validation</h3>
              <p className="text-sm text-white/60 mb-6">Run automated checks against the backend validation engine to ensure compliance with SESR-001 through SESR-012 standards.</p>
              
              <div className="bg-[var(--color-surface)] border border-emerald-500/30 rounded-2xl p-8 text-center max-w-2xl mx-auto mt-12">
                <ShieldCheck className="w-16 h-16 text-emerald-500/50 mx-auto mb-4" />
                <h4 className="text-xl font-bold text-white mb-2">Run Conformance Suite</h4>
                <p className="text-sm text-white/50 mb-6">Executes `conformance_engine.py` on the backend to verify all decision boundaries, logging traces, and human authority rules are currently enforced.</p>
                <button className="bg-emerald-600 hover:bg-emerald-500 text-white px-8 py-3 rounded-2xl text-sm font-bold shadow-lg transition-colors">
                  Initiate SESR Validation Check
                </button>
              </div>
            </div>
          )}

          {/* Audit Logs Tab */}
          {activeTab === 'audit-logs' && (
            <div className="bg-white/5 border border-white/10 rounded-2xl shadow-sm animate-in fade-in max-w-[1400px] mx-auto p-6">
              <h3 className="text-base font-bold text-white mb-6 flex items-center gap-2">
                <ShieldCheck className="w-5 h-5 text-[var(--color-accent)]" /> Super Admin Audit Trail
              </h3>
              <div className="overflow-x-auto">
                <table className="w-full text-left border-collapse">
                  <thead>
                    <tr className="bg-white/10 text-[11px] uppercase tracking-wider text-white/60 font-bold border-b border-white/10">
                      <th className="p-4">Timestamp</th>
                      <th className="p-4">Action</th>
                      <th className="p-4">Resource Target</th>
                      <th className="p-4">IP Address</th>
                    </tr>
                  </thead>
                  <tbody>
                    {auditLogs.map((log) => (
                      <tr key={log.id} className="border-b border-white/10 hover:bg-white/10 transition-colors cursor-pointer">
                        <td className="p-4 text-xs font-bold text-white">{log.time}</td>
                        <td className="p-4">
                          <span className="px-2 py-1 text-[10px] font-bold uppercase rounded bg-[var(--color-surface-raised)]/20 text-white border border-[var(--color-text-primary)]">
                            {log.action.replace('_', ' ')}
                          </span>
                        </td>
                        <td className="p-4 text-sm font-medium text-white/70">{log.resource}</td>
                        <td className="p-4 text-xs text-white/60 font-mono">{log.ip}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

        </div>

        {/* Invite Modal */}
        {restore && <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4">
          <form role="dialog" aria-modal="true" aria-label="Restore organization" onSubmit={e => {e.preventDefault(); void changeStatus(restore.id,'restore',restore.reason.trim());}}
            className="w-full max-w-md rounded-[24px] bg-[var(--color-surface)] p-6 space-y-4 shadow-2xl">
            <h3 className="text-lg font-bold">Restore {restore.name} to Suspended</h3>
            <label className="block text-sm">Reason<textarea required value={restore.reason} onChange={e => setRestore({...restore,reason:e.target.value})}
              className="mt-1 w-full rounded-2xl border border-white/10 bg-white/5 px-3 py-2"/></label>
            {orgMsg && <p role="alert" className="text-rose-300">{orgMsg}</p>}
            <div className="flex gap-2"><Button type="submit" disabled={!!changingId || !restore.reason.trim()}>Restore</Button>
            <Button type="button" variant="secondary" disabled={!!changingId} onClick={() => setRestore(null)}>Cancel</Button></div>
          </form></div>}
        {profile && <div className="fixed inset-0 bg-black/60 backdrop-blur-sm flex items-center justify-center z-50 p-4">
          <div role="dialog" aria-modal="true" aria-label="Organization profile" className="bg-[var(--color-surface)] rounded-[24px] w-full max-w-2xl max-h-[90vh] overflow-y-auto scroll-pt-20 shadow-2xl text-white">
            <OrganizationProfile key={profile.id || 'new'} id={profile.id} platform onClose={() => setProfile(null)}
              onSaved={() => setDirectoryVersion(v => v+1)} />
          </div></div>}

      </main>
    </div>
  );
};
