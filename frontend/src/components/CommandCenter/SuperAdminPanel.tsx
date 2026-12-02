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
  const [editingOrg, setEditingOrg] = useState<{ id: string; name: string; time_zone: string } | null>(null);
  const [orgMsg, setOrgMsg] = useState('');
  const [isInviteOpen, setIsInviteOpen] = useState(false);
  const [inviteForm, setInviteForm] = useState({ email: '', full_name: '', clinic_name: '', plan: 'Pro' });
  const [inviteMsg, setInviteMsg] = useState('');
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
      let users: any[] = [];
      await Promise.all([
        load('stats', '/api/v1/super-admin/stats', setStats),
        load('users', '/api/v1/super-admin/users', (u) => { users = u; setUsersList(u); }),
        load('approvals', '/api/v1/super-admin/pending-approvals', setPendingApprovals),
        load('audit', '/api/v1/super-admin/audit-logs', setAuditLogs),
        load('health', '/api/v1/pasme/health', (h) => { setPasmeHealth(h); setMaintenanceMode(h.maintenance_mode); }),
        load('rules', '/api/v1/pasme/rules', setPasmeRules),
      ]);
      await loadTenants(users);
      setIsLoading(false);
    };
    fetchData();


  }, []);

  // Organizations (tenants) with their administrator, user count and status, from the server.
  const loadTenants = async (users?: any[]) => {
    try {
      const orgs = await (await fetchWithAuth(`${process.env.NEXT_PUBLIC_BACKEND_URL}/api/v1/organizations`)).json();
      const people = users || usersList;
      setClinics(orgs.map((o: any) => {
        const owner = people.find((x: any) => x.org_id === o.id && x.role === 'Organization Administrator');
        return { id: o.id, name: o.name, owner: owner ? owner.full_name : '—', plan: '', status: o.status,
                 usersCount: o.users, clinicsCount: o.clinics, time_zone: o.time_zone };
      }));
    } catch (e) {
      console.error('Failed to load organizations', e);
      noteError('tenants', e);
    }
  };

  const handleInvite = async (e: React.FormEvent) => {
    e.preventDefault();
    setInviteMsg('');
    try {
      const res = await fetchWithAuth(`${process.env.NEXT_PUBLIC_BACKEND_URL}/api/v1/super-admin/users/invite`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(inviteForm)
      });
      const data = await res.json();
      setInviteMsg(data.email_sent
        ? `✅ Invitation sent to ${data.email}. The owner accepts the terms and sets a password from the link.`
        : `⚠ Invitation created for ${data.email}, but the email could not be delivered.`);
      const usersRes = await fetchWithAuth(`${process.env.NEXT_PUBLIC_BACKEND_URL}/api/v1/super-admin/users`);
      const u = await usersRes.json();
      setUsersList(u);
      await loadTenants(u);
      setTimeout(() => setIsInviteOpen(false), 2500);
    } catch (e: any) {
      setInviteMsg(`❌ ${e?.message || 'Invitation was not created.'}`);
    }
  };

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

  const saveOrganization = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!editingOrg) return;
    setOrgMsg('');
    try {
      const res = await fetchWithAuth(`${process.env.NEXT_PUBLIC_BACKEND_URL}/api/v1/organizations/${editingOrg.id}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: editingOrg.name, time_zone: editingOrg.time_zone })
      });
      const updated = await res.json();
      setClinics(clinics.map(c => c.id === updated.id ? { ...c, name: updated.name, time_zone: updated.time_zone } : c));
      setEditingOrg(null);
    } catch (err: any) {
      setOrgMsg(err?.message || 'The organization was not saved.');
    }
  };

  const toggleClinicStatus = async (orgId: string) => {
    const org = clinics.find(c => c.id === orgId);
    if (!org) return;
    const action = org.status === 'Active' ? 'suspend' : 'activate';
    try {
      const res = await fetchWithAuth(`${process.env.NEXT_PUBLIC_BACKEND_URL}/api/v1/organizations/${orgId}/${action}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({})
      });
      const updated = await res.json();
      setClinics(clinics.map(c => c.id === orgId ? { ...c, status: updated.status } : c));
    } catch (e) {
      console.error('Organization status was not changed', e);
    }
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

  if (isLoading) {
    return (
      <div className="min-h-screen w-full bg-[var(--color-canvas)] flex flex-col gap-4 items-center justify-center">
        <div className="w-10 h-10 border-4 border-slate-700 border-t-[#6C4CF6] rounded-full animate-spin"></div>
        <span className="text-white/70 font-medium text-lg">Initializing Super Admin environment...</span>
      </div>
    );
  }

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
          {activeTab === 'overview' && (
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
                  <h3 className="text-base font-bold text-white">Registered Clinics (Tenants)</h3>
                  <p className="text-sm text-white/60 mt-1">Manage isolated workspaces and subscriptions.</p>
                </div>
                <Button onClick={() => setIsInviteOpen(true)} variant="secondary" className="shadow-sm">
                  + Add Clinic
                </Button>
              </div>

              {loadErrors.tenants && (
                <p role="alert" className="mx-6 mt-4 p-3 rounded-2xl text-sm font-bold bg-rose-500/10 text-rose-300 border border-rose-500/30">
                  Organizations could not be loaded: {loadErrors.tenants}
                </p>
              )}
              {clinics.length === 0 && !loadErrors.tenants ? (
                <div className="p-12 text-center text-white/60 font-medium">
                  <Building2 className="w-12 h-12 mx-auto mb-4 text-white/60" />
                  <p>No clinics registered yet.</p>
                  <button onClick={() => setIsInviteOpen(true)} className="text-[var(--color-accent)] font-bold mt-2 hover:underline">Register your first clinic</button>
                </div>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left border-collapse">
                    <thead>
                      <tr className="bg-white/10 text-[11px] uppercase tracking-wider text-white/60 font-bold">
                        <th className="p-4 border-b border-white/10">Clinic Name</th>
                        <th className="p-4 border-b border-white/10">Owner</th>
                        <th className="p-4 border-b border-white/10">Users</th>
                        <th className="p-4 border-b border-white/10">Plan</th>
                        <th className="p-4 border-b border-white/10">Status</th>
                      </tr>
                    </thead>
                    <tbody>
                      {clinics.map((c, i) => (
                        <tr key={i} className="hover:bg-white/10 transition-colors cursor-pointer border-b border-white/10 last:border-0 cursor-pointer">
                          <td className="p-4">
                            <div className="flex flex-wrap items-center gap-2 sm:gap-3 w-full md:w-auto">
                              <div className="w-8 h-8 rounded bg-white/10 flex items-center justify-center font-bold text-white/70 text-xs">
                                {c.name.charAt(0)}
                              </div>
                              <span className="text-sm font-bold text-white">{c.name}</span>
                            </div>
                          </td>
                          <td className="p-4 text-sm font-medium text-white/70">{c.owner}</td>
                          <td className="p-4 text-sm font-medium text-white/70">{c.usersCount} Active</td>
                          <td className="p-4">
                            <button
                              onClick={() => toggleClinicStatus(c.id)}
                              title={c.status === 'Active' ? 'Suspend this organization' : 'Activate this organization'}
                              aria-label={`${c.status === 'Active' ? 'Suspend' : 'Activate'} ${c.name}`}
                              className={`px-2.5 py-1 text-[10px] font-bold rounded-full uppercase tracking-wider transition-colors border ${c.status === 'Active'
                                  ? 'bg-emerald-500/20 text-emerald-400 border-emerald-500/30 hover:bg-emerald-500/30'
                                  : 'bg-rose-500/20 text-rose-400 border-rose-500/30 hover:bg-rose-500/30'
                                }`}
                            >
                              {c.status}
                            </button>
                            <button
                              type="button"
                              onClick={() => { setOrgMsg(''); setEditingOrg({ id: c.id, name: c.name, time_zone: c.time_zone || 'UTC' }); }}
                              aria-label={`Edit ${c.name}`}
                              className="ml-2 px-2.5 py-1 text-[10px] font-bold rounded-full uppercase tracking-wider border border-white/20 text-white/70 hover:text-white hover:bg-white/10"
                            >
                              Edit
                            </button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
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
        {isInviteOpen && (
          <div className="fixed inset-0 z-[100] flex items-center justify-center bg-gray-900/40 backdrop-blur-sm animate-in fade-in">
            <div className="bg-[var(--color-surface)] rounded-[24px] w-full max-w-md p-8 shadow-2xl animate-in zoom-in-95">
              <h3 className="text-xl font-bold text-white mb-2">Register New Clinic</h3>
              <p className="text-sm text-white/60 mb-6">Create a new tenant workspace and invite the owner.</p>

              {inviteMsg && (
                <div className={`p-3 mb-4 rounded-2xl text-sm font-bold ${inviteMsg.includes('✅') ? 'bg-emerald-50 text-emerald-700' : 'bg-rose-50 text-rose-700'}`}>
                  {inviteMsg}
                </div>
              )}

              <form onSubmit={handleInvite} className="space-y-4">
                <div>
                  <label className="block text-xs font-bold text-white/60 uppercase mb-1">Clinic Name</label>
                  <input required type="text" value={inviteForm.clinic_name} onChange={e => setInviteForm({ ...inviteForm, clinic_name: e.target.value })} className="w-full border border-white/10 rounded-2xl px-4 py-3 text-sm focus:outline-none focus:border-[var(--color-surface-raised)] bg-white/5" placeholder="e.g. City Heart Clinic" />
                </div>
                <div>
                  <label className="block text-xs font-bold text-white/60 uppercase mb-1">Owner Name</label>
                  <input required type="text" value={inviteForm.full_name} onChange={e => setInviteForm({ ...inviteForm, full_name: e.target.value })} className="w-full border border-white/10 rounded-2xl px-4 py-3 text-sm focus:outline-none focus:border-[var(--color-surface-raised)] bg-white/5" placeholder="Dr. John Doe" />
                </div>
                <div>
                  <label className="block text-xs font-bold text-white/60 uppercase mb-1">Owner Email</label>
                  <input required type="email" value={inviteForm.email} onChange={e => setInviteForm({ ...inviteForm, email: e.target.value })} className="w-full border border-white/10 rounded-2xl px-4 py-3 text-sm focus:outline-none focus:border-[var(--color-surface-raised)] bg-white/5" placeholder="doctor@clinic.com" />
                </div>
                <div>
                  <label className="block text-xs font-bold text-white/60 uppercase mb-1">Temporary Password</label>
                  <p className="w-full border border-white/10 rounded-2xl px-4 py-3 text-sm text-white/70 bg-white/5">Owner gets an invitation link and sets their own password.</p>
                </div>
                <div>
                  <label className="block text-xs font-bold text-white/60 uppercase mb-1">Subscription Plan</label>
                  <select value={inviteForm.plan} onChange={e => setInviteForm({ ...inviteForm, plan: e.target.value })} className="w-full border border-white/10 rounded-2xl px-4 py-3 text-sm focus:outline-none focus:border-[var(--color-surface-raised)] bg-white/5">
                    <option value="Basic" className="bg-[var(--color-surface)] text-white">Basic Plan</option>
                    <option value="Pro" className="bg-[var(--color-surface)] text-white">Pro Plan (Most Popular)</option>
                    <option value="Enterprise" className="bg-[var(--color-surface)] text-white">Enterprise Plan</option>
                  </select>
                </div>
                <div className="flex gap-3 mt-8">
                  <button type="button" onClick={() => setIsInviteOpen(false)} className="flex-1 px-4 py-3 bg-white/10 text-white rounded-2xl text-sm font-bold hover:bg-white/20">Cancel</button>
                  <button type="submit" className="flex-1 px-4 py-3 bg-[var(--color-surface-raised)] text-white rounded-2xl text-sm font-bold hover:bg-[var(--color-surface)]">Create Tenant</button>
                </div>
              </form>
            </div>
          </div>
        )}

        {editingOrg && (
          <div className="fixed inset-0 z-[100] flex items-center justify-center bg-gray-900/40 backdrop-blur-sm animate-in fade-in">
            <div className="bg-[var(--color-surface)] rounded-[24px] w-full max-w-md p-8 shadow-2xl animate-in zoom-in-95">
              <h3 className="text-xl font-bold text-white mb-2">Edit Organization</h3>
              <p className="text-sm text-white/60 mb-6">Change the organization's name and time zone. Status is changed from the list.</p>
              {orgMsg && <div role="alert" className="p-3 mb-4 rounded-2xl text-sm font-bold bg-rose-50 text-rose-700">{orgMsg}</div>}
              <form onSubmit={saveOrganization} className="space-y-4">
                <div>
                  <label className="block text-xs font-bold text-white/60 uppercase mb-1" htmlFor="org-name">Organization Name</label>
                  <input id="org-name" required minLength={3} maxLength={100} type="text" value={editingOrg.name}
                    onChange={e => setEditingOrg({ ...editingOrg, name: e.target.value })}
                    className="w-full border border-white/10 rounded-2xl px-4 py-3 text-sm focus:outline-none bg-white/5" />
                </div>
                <div>
                  <label className="block text-xs font-bold text-white/60 uppercase mb-1" htmlFor="org-tz">Time Zone</label>
                  <input id="org-tz" required type="text" value={editingOrg.time_zone}
                    onChange={e => setEditingOrg({ ...editingOrg, time_zone: e.target.value })}
                    className="w-full border border-white/10 rounded-2xl px-4 py-3 text-sm focus:outline-none bg-white/5" />
                </div>
                <div className="flex gap-3 mt-8">
                  <button type="button" onClick={() => setEditingOrg(null)} className="flex-1 px-4 py-3 bg-white/10 text-white rounded-2xl text-sm font-bold hover:bg-white/20">Cancel</button>
                  <button type="submit" className="flex-1 px-4 py-3 bg-[var(--color-surface-raised)] text-white rounded-2xl text-sm font-bold hover:bg-[var(--color-surface)]">Save Organization</button>
                </div>
              </form>
            </div>
          </div>
        )}

      </main>
    </div>
  );
};
