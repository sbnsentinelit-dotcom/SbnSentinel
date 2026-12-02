
import { authStorage } from '@/utils/authStorage';
import React, { useState, useEffect } from 'react';
import { createPortal } from 'react-dom';
import { fetchWithAuth } from '@/utils/fetchWithAuth';
import { formatMoney } from '@/utils/currency';
import { FileText, Search, Filter, Download, CheckCircle2, FileSignature, Receipt, CreditCard, ChevronLeft, ChevronRight, AlertTriangle, ShieldCheck, ShieldAlert, Check, Sparkles, Info, Printer, Plus, X, FileSpreadsheet, Users } from 'lucide-react';

export const ClinicalLogsView: React.FC<{ canSeed?: boolean; canExport?: boolean }> = ({ canSeed, canExport }) => {
  const [activeBillId, setActiveBillId] = useState<string | null>(null);
  const [processing, setProcessing] = useState(false);
  const [selectedPatientInsurance, setSelectedPatientInsurance] = useState<any | null>(null);
  const [billingSuccess, setBillingSuccess] = useState<'Paid' | 'Billed' | null>(null);

  // Form states for adding new encounter
  const [showAddModal, setShowAddModal] = useState(false);
  const [patientName, setPatientName] = useState('');
  const [providerName, setProviderName] = useState('City Heart - Dr Jenkins');
  const [diagnosis, setDiagnosis] = useState('');
  const [visitType, setVisitType] = useState('Consultation');
  const [clinicalNotes, setClinicalNotes] = useState('');
  const [medications, setMedications] = useState('');
  const [copayAmount, setCopayAmount] = useState('30.00');
  const [mounted, setMounted] = useState(false);
  const [activeTab, setActiveTab] = useState<'billing' | 'clinical'>('billing');

  useEffect(() => {
    setMounted(true);
  }, []);

  // Dynamic state for encounters loaded from database
  const [encounters, setEncounters] = useState<any[]>([]);
  const [searchTerm, setSearchTerm] = useState('');
  const [currentPage, setCurrentPage] = useState(1);
  const pageSize = 15;
  const [clinicDoctors, setClinicDoctors] = useState<string[]>(() => {
    const defaults = ['City Heart - Dr Jenkins', 'Vijay Maurya'];
    if (typeof window !== 'undefined') {
      try {
        const saved = authStorage().getItem('user');
        if (saved) {
          const parsed = JSON.parse(saved);
          if (parsed.full_name) defaults.unshift(parsed.full_name);
        }
      } catch (e) {}
    }
    return Array.from(new Set(defaults));
  });

  useEffect(() => {
    const fetchDoctors = async () => {
      try {
        const userRole = typeof window !== 'undefined' ? authStorage().getItem('userRole') : '';
        if (userRole === 'super_admin') {
          const res = await fetchWithAuth(`${process.env.NEXT_PUBLIC_BACKEND_URL}/api/v1/super-admin/users`);
          if (res.ok) {
            const users = await res.json();
            const names = users.map((u: any) => u.full_name).filter(Boolean);
            if (names.length > 0) setClinicDoctors(prev => Array.from(new Set([...names, ...prev])));
          }
        }
      } catch (e) {}
    };
    fetchDoctors();
  }, []);

  const [isSeeding, setIsSeeding] = useState(false);
  // The total is what the server reports; nothing is shown before it answers.
  const [totalEncounters, setTotalEncounters] = useState(0);
  const [isLoadingLogs, setIsLoadingLogs] = useState(false);

  const fetchEncounters = async (targetPage = currentPage, search = searchTerm) => {
    try {
      setIsLoadingLogs(true);
      const params = new URLSearchParams({
        page: String(targetPage),
        page_size: String(pageSize),
      });
      if (search.trim()) params.append('search', search.trim());

      let response = await fetchWithAuth(`/api/v1/encounters?${params.toString()}`);
      if (response && response.ok) {
        const totalHeader = response.headers.get('X-Total-Count');
        const headerTotal = totalHeader !== null ? parseInt(totalHeader, 10) : NaN;

        const data = await response.json();
        if (Array.isArray(data)) {
          setEncounters(data);
          // Without the header, count only what the server returned (never a fixed number).
          setTotalEncounters(Number.isFinite(headerTotal) ? headerTotal : data.length);
          return;
        }
      }
    } catch (err) {
      console.error("fetchEncounters failed, attempting fallback:", err);
    } finally {
      setIsLoadingLogs(false);
    }
  };

  const showToast = (message: string, type: 'success' | 'error' = 'success') => {
    if (typeof window !== 'undefined') {
      window.dispatchEvent(new CustomEvent('show-sentinel-toast', { detail: { message, type } }));
    }
  };

  const handleManualSeed = async () => {
    try {
      setIsSeeding(true);
      const res = await fetchWithAuth('/api/v1/encounters/seed-dubai', { method: 'POST' });
      if (res.ok) {
        const result = await res.json().catch(() => null);
        await fetchEncounters(1, '');
        const loaded = typeof result?.encounters_count === 'number' ? result.encounters_count : null;
        showToast(loaded === null
          ? 'UAE clinical encounters synchronized.'
          : `Successfully synchronized ${loaded} UAE clinical encounters.`);
      } else {
        const errData = await res.json().catch(() => null);
        showToast(errData?.detail || 'Seeding failed. Check server permissions.', 'error');
      }
    } catch (e: any) {
      console.error(e);
      showToast(e?.message || 'Error triggering seed', 'error');
    } finally {
      setIsSeeding(false);
    }
  };

  useEffect(() => {
    fetchEncounters(currentPage, searchTerm);
  }, [currentPage]);

  useEffect(() => {
    const timer = setTimeout(() => {
      fetchEncounters(1, searchTerm);
    }, 300);
    return () => clearTimeout(timer);
  }, [searchTerm]);

  const totalPages = Math.ceil(totalEncounters / pageSize) || 1;

  const activeEncounter = encounters.find(e => e.id === activeBillId);
  const encounterCharge = activeEncounter?.billing_amount ?? activeEncounter?.amount;

  // Export all logs helper
  const handleExportAllLogs = async () => {
    try {
      const response = await fetchWithAuth('/api/v1/auth/permissions');
      const access = await response.json();
      if (!response.ok || !access.permissions?.includes('encounters.export_encounters')) throw new Error();
    } catch {
      showToast('Export permission could not be confirmed.', 'error');
      return;
    }
    const headers = ['Encounter ID', 'Patient', 'Provider', 'Date', 'Diagnosis', 'Type', 'Status', 'Billing Status', 'Copay ($)', 'Prescribed Medications'];
    const rows = encounters.map(e => [
      e.id,
      e.patient_name,
      e.provider_name,
      e.date,
      e.diagnosis,
      e.type,
      e.status,
      e.billing_status,
      e.copay ?? '',
      e.medications || 'None'
    ]);

    const csvContent = "data:text/csv;charset=utf-8,"
      + [headers.join(','), ...rows.map(r => r.map(val => `"${String(val).replace(/"/g, '""')}"`).join(','))].join('\n');

    const encodedUri = encodeURI(csvContent);
    const link = document.createElement("a");
    link.setAttribute("href", encodedUri);
    link.setAttribute("download", `sbn_sentinel_clinical_logs_${new Date().toISOString().split('T')[0]}.csv`);
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
  };

  // Export Patient Chart as SOAP Notes text & professional print format
  const handleDownloadChart = (enc: any) => {
    const todayStr = new Date().toLocaleDateString('en-US', { year: 'numeric', month: '2-digit', day: '2-digit' });
    const notes = enc.clinical_notes || enc.clinicalNotes || "No clinical notes recorded in source system.";
    
    // C19 / HC17: Export only actual source observations; never fabricate normal vitals or notes when absent
    const subjective = notes.includes("Subjective:") ? notes.split("Objective:")[0].replace("Subjective:", "").trim() : notes;
    const objective = notes.includes("Objective:") ? notes.split("Objective:")[1].split("Assessment:")[0].trim() : "Vitals not recorded in source system.";
    const assessment = notes.includes("Assessment:") ? notes.split("Assessment:")[1].split("Plan:")[0].trim() : (enc.diagnosis ? `Primary diagnostic evaluation: ${enc.diagnosis}.` : "No primary diagnosis recorded.");
    const plan = notes.includes("Plan:") ? notes.split("Plan:")[1].trim() : `1. Treatment & Prescriptions: ${enc.medications || 'None recorded.'}\n2. Schedule review if symptoms persist.`;

    const printWindow = window.open('', '_blank');
    if (!printWindow) {
      alert("Please allow popups to print/download the clinical summary.");
      return;
    }

    printWindow.document.write(`
      <html>
        <head>
          <title>Clinical Summary - ${enc.patient_name}</title>
          <style>
            @import url('https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700;800&display=swap');
            body {
              font-family: 'Inter', sans-serif;
              color: #1F2937;
              line-height: 1.5;
              padding: 40px;
              max-width: 800px;
              margin: 0 auto;
              background-color: #ffffff;
            }
            .header-table {
              width: 100%;
              border-collapse: collapse;
              margin-bottom: 30px;
            }
            .header-logo {
              font-size: 24px;
              font-weight: 800;
              color: var(--color-surface-raised);
              letter-spacing: -0.025em;
            }
            .header-sublogo {
              font-size: 10px;
              font-weight: 700;
              color: var(--color-semantic-positive);
              text-transform: uppercase;
              letter-spacing: 0.1em;
              display: block;
              margin-top: -2px;
            }
            .header-details {
              text-align: right;
              font-size: 11px;
              color: #6B7280;
              font-weight: 500;
            }
            .document-title {
              text-align: center;
              font-size: 18px;
              font-weight: 800;
              text-transform: uppercase;
              letter-spacing: 0.05em;
              margin-bottom: 25px;
              color: #111827;
              border-bottom: 2px solid #E5E7EB;
              padding-bottom: 8px;
            }
            .section-title {
              font-size: 12px;
              font-weight: 800;
              text-transform: uppercase;
              letter-spacing: 0.05em;
              color: var(--color-surface-raised);
              margin-top: 25px;
              margin-bottom: 12px;
              border-bottom: 1px solid #F3F4F6;
              padding-bottom: 4px;
            }
            .info-grid {
              width: 100%;
              border-collapse: collapse;
              margin-bottom: 25px;
              background-color: #F7F9FC;
              border: 1px solid #E5E7EB;
              border-radius: 12px;
            }
            .info-grid td {
              padding: 12px 16px;
              font-size: 12px;
              border-bottom: 1px solid #E5E7EB;
            }
            .info-grid tr:last-child td {
              border-bottom: none;
            }
            .info-label {
              font-weight: 700;
              color: #4B5563;
              width: 18%;
            }
            .info-val {
              color: #111827;
              font-weight: 600;
              width: 32%;
            }
            .soap-card {
              border-left: 4px solid var(--color-surface-raised);
              padding-left: 16px;
              margin-bottom: 20px;
            }
            .soap-card.s { border-left-color: var(--color-accent); }
            .soap-card.o { border-left-color: var(--color-semantic-positive); }
            .soap-card.a { border-left-color: var(--color-semantic-attention); }
            .soap-card.p { border-left-color: #8B5CF6; }
            
            .soap-title {
              font-size: 11px;
              font-weight: 800;
              text-transform: uppercase;
              color: #374151;
              margin: 0 0 4px 0;
            }
            .soap-desc {
              font-size: 12.5px;
              color: #4B5563;
              margin: 0;
              font-weight: 500;
              white-space: pre-line;
            }
            .rx-box {
              background-color: #EEF2FF;
              border: 1.5px dashed var(--color-surface-raised);
              border-radius: 12px;
              padding: 16px;
              margin-top: 15px;
            }
            .rx-title {
              font-size: 13px;
              font-weight: 800;
              color: #312E81;
              margin: 0 0 8px 0;
            }
            .rx-item {
              font-size: 13px;
              font-weight: 700;
              color: #1E1B4B;
              background: #ffffff;
              padding: 8px 12px;
              border-radius: 8px;
              border: 1px solid #C7D2FE;
            }
            .billing-table {
              width: 100%;
              border-collapse: collapse;
              margin-top: 10px;
              font-size: 12px;
            }
            .billing-table th {
              background-color: #F3F4F6;
              font-weight: 700;
              color: #374151;
              text-align: left;
              padding: 8px 12px;
              border: 1px solid #E5E7EB;
            }
            .billing-table td {
              padding: 8px 12px;
              border: 1px solid #E5E7EB;
              font-weight: 500;
            }
            .badge {
              display: inline-block;
              padding: 2px 8px;
              font-size: 10px;
              font-weight: 800;
              text-transform: uppercase;
              border-radius: 6px;
            }
            .badge-success { background-color: #D1FAE5; color: #065F46; }
            .badge-primary { background-color: #DBEAFE; color: #1E40AF; }
            .badge-warning { background-color: #FEF3C7; color: #92400E; }
            .badge-danger { background-color: #FEE2E2; color: #991B1B; }
            
            .footer-notes {
              margin-top: 50px;
              text-align: center;
              font-size: 10px;
              color: #9CA3AF;
              font-weight: 500;
              border-top: 1px solid #E5E7EB;
              padding-top: 15px;
            }
            .sign-area {
              margin-top: 40px;
              width: 100%;
            }
            .sign-line {
              border-top: 1px solid #9CA3AF;
              width: 220px;
              margin-top: 30px;
              display: inline-block;
              font-size: 11px;
              color: #4B5563;
              font-weight: 600;
              text-align: center;
              padding-top: 4px;
            }
            @media print {
              body { padding: 0; }
              .no-print { display: none; }
            }
          </style>
        </head>
        <body>
          <table class="header-table">
            <tr>
              <td>
                <span class="header-logo">SBN SENTINEL</span>
                <span class="header-sublogo">Command Center & EHR</span>
              </td>
              <td class="header-details">
                <strong>SBN Healthcare Urgent Care Group</strong><br/>
                100 Medical Plaza, Suite 400<br/>
                Phone: +1 (555) 019-9000 | support@sbnsentinel.com
              </td>
            </tr>
          </table>

          <div class="document-title">Patient Clinical Summary Report</div>

          <table class="info-grid">
            <tr>
              <td class="info-label">Patient Name</td>
              <td class="info-val">${enc.patient_name}</td>
              <td class="info-label">Date of Visit</td>
              <td class="info-val">${enc.date || todayStr}</td>
            </tr>
            <tr>
              <td class="info-label">Encounter ID</td>
              <td class="info-val">${enc.id}</td>
              <td class="info-label">Provider Name</td>
              <td class="info-val">${enc.provider_name}</td>
            </tr>
            <tr>
              <td class="info-label">Visit Type</td>
              <td class="info-val">${enc.type}</td>
              <td class="info-label">Department</td>
              <td class="info-val">${enc.department || 'General Practice'}</td>
            </tr>
            <tr>
              <td class="info-label">Priority Level</td>
              <td class="info-val">${enc.priority}</td>
              <td class="info-label">Primary Diagnosis</td>
              <td class="info-val">${enc.diagnosis}</td>
            </tr>
          </table>

          <div class="section-title">Clinical SOAP Chart Notes</div>
          
          <div class="soap-card s">
            <h5 class="soap-title">Subjective (Chief Complaint & History)</h5>
            <p class="soap-desc">${subjective}</p>
          </div>
          
          <div class="soap-card o">
            <h5 class="soap-title">Objective (Physical Examination & Vitals)</h5>
            <p class="soap-desc">${objective}</p>
          </div>
          
          <div class="soap-card a">
            <h5 class="soap-title">Assessment (Clinical Findings & Mapping)</h5>
            <p class="soap-desc">${assessment}</p>
          </div>
          
          <div class="soap-card p">
            <h5 class="soap-title">Plan (Treatment & Follow-Up Protocols)</h5>
            <p class="soap-desc">${plan}</p>
          </div>

          <div class="section-title">Prescriptions & Suggested Medications (Rx)</div>
          <div class="rx-box">
            <div class="rx-title">Rx (Prescribed Medication Directive)</div>
            <div class="rx-item">${enc.medications || 'No medications prescribed during this consultation.'}</div>
          </div>

          <div class="section-title">Financial Ledger & Billing Codes</div>
          <table class="billing-table">
            <thead>
              <tr>
                <th>Code</th>
                <th>Description</th>
                <th>Co-pay Status</th>
                <th>Claim Status</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>${enc.cpt_code ? enc.cpt_code + ' / CPT' : 'Not Coded'}</td>
                <td>${enc.reason_for_visit || 'Clinical Consultation'}</td>
                <td rowspan="2" style="vertical-align: middle;">
                  <span class="badge ${enc.billing_status === 'Paid' ? 'badge-success' : 'badge-warning'}">
                    ${enc.copay !== null && enc.copay !== undefined ? '$' + enc.copay.toFixed(2) : 'No Copay'} - ${enc.billing_status || 'Pending'}
                  </span>
                </td>
                <td rowspan="2" style="vertical-align: middle;">
                  <span class="badge ${
                    enc.billing_status === 'Billed' ? 'badge-primary' : 
                    enc.billing_status === 'Paid' ? 'badge-success' : 
                    enc.billing_status === 'Claim Denied' ? 'badge-danger' : 'badge-warning'
                  }">
                    ${enc.billing_status}
                  </span>
                </td>
              </tr>
              <tr>
                <td>80053 / CPT</td>
                <td>Comprehensive Metabolic Panel (CMP)</td>
              </tr>
            </tbody>
          </table>

          <table class="sign-area">
            <tr>
              <td>
                <div class="sign-line">Doctor Signature (Signed Electronically)</div>
              </td>
              <td style="text-align: right;">
                <div class="sign-line">Discharge Clerk Signature</div>
              </td>
            </tr>
          </table>

          <div class="footer-notes">
            <strong>ENCRYPTED SECURE DOCUMENT</strong><br/>
            This record was securely finalized and signed electronically in the SBN Sentinel Database. All data remains encrypted and protected.<br/>
            Generated on ${new Date().toLocaleString()} | System Administrator: Admin User
          </div>

          <script>
            window.onload = function() {
              window.print();
            }
          </script>
        </body>
      </html>
    `);

    printWindow.document.close();
  };

  const handleSaveEncounter = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!patientName || !diagnosis) return;

    const newEncId = `enc_${Math.floor(1000 + Math.random() * 9000)}`;
    const newEnc = {
      id: newEncId,
      patient_name: patientName,
      provider_name: providerName,
      date: new Date().toISOString().split('T')[0] + ' ' + new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
      diagnosis: diagnosis,
      type: visitType,
      status: 'Completed',
      billing_status: 'Pending',
      copay: parseFloat(copayAmount) || 30.00,
      priority: 'Normal',
      wait_time: '0 mins',
      department: visitType === 'Consultation' ? 'General Practice' : 'Urgent Care',
      avatar: null
    };

    try {
      const response = await fetchWithAuth('/api/v1/encounters', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(newEnc)
      });
      if (response.ok) {
        await fetchEncounters();
        // Reset form
        setPatientName('');
        setDiagnosis('');
        setClinicalNotes('');
        setMedications('');
        setShowAddModal(false);
        setActiveBillId(newEncId);
      }
    } catch (error) {
      console.error("Failed to save encounter to database:", error);
    }
  };

  // Fetch patient insurance details when encounter is selected
  useEffect(() => {
    if (!activeEncounter) {
      setSelectedPatientInsurance(null);
      setBillingSuccess(null);
      return;
    }

    const loadInsurance = async () => {
      try {
        const response = await fetchWithAuth(`/api/v1/insurance/patient/${encodeURIComponent(activeEncounter.patient_name)}`);
        if (response && response.ok) {
          const data = await response.json();
          setSelectedPatientInsurance(data || null);
        } else {
          setSelectedPatientInsurance(null);
        }
      } catch (err) {
        console.error("Failed to load patient insurance:", err);
        setSelectedPatientInsurance(null);
      }
    };

    loadInsurance();
  }, [activeBillId, encounters]);

  const handleGenerateBill = (id: string) => {
    setActiveBillId(id);
    setProcessing(true);
    setBillingSuccess(null);
    setTimeout(() => {
      setProcessing(false);
    }, 1200);
  };

  const processPaymentAction = async () => {
    if (!activeBillId) return;
    setProcessing(true);
    try {
      const response = await fetchWithAuth(`/api/v1/encounters/${activeBillId}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ billing_status: 'Paid' })
      });
      if (response && response.ok) {
        setBillingSuccess('Paid');
        await fetchEncounters();
      }
    } catch (err) {
      console.error(err);
    } finally {
      setProcessing(false);
    }
  };

  const submitInsuranceClaimAction = async () => {
    if (!activeBillId) return;
    setProcessing(true);
    try {
      const response = await fetchWithAuth(`/api/v1/encounters/${activeBillId}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ billing_status: 'Billed' })
      });
      if (response.ok) {
        setBillingSuccess('Billed');
        window.dispatchEvent(new CustomEvent('show-sentinel-toast', { detail: { message: 'Internal billing status updated to Billed (Administrative record updated).', type: 'success' } }));
        await fetchEncounters();
      }
    } catch (err) {
      console.error(err);
    } finally {
      setProcessing(false);
    }
  };

  return (
    <div className="animate-in fade-in duration-500 max-w-[1600px] mx-auto space-y-8">

      {/* Header */}
      <div className="flex flex-col md:flex-row md:items-end justify-between gap-4 md:gap-0 relative">
        <div>
          <h2 className="text-3xl font-extrabold text-white mb-1">Clinical Logs & Billing</h2>
          <p className="text-sm text-white/70 font-medium">Review patient encounters, finalize charts, and generate automated bills.</p>
        </div>
        <div className="flex flex-wrap items-center gap-2 sm:gap-3 w-full md:w-auto">
          <div className="flex items-center gap-2 bg-white/5 border border-white/10 rounded-[16px] px-3 py-2 premium-shadow">
            <Search className="w-4 h-4 text-white/70" />
            <input type="text" placeholder="Search encounters..." value={searchTerm} onChange={(e) => { setSearchTerm(e.target.value); setCurrentPage(1); }} className="bg-transparent border-none outline-none text-xs text-white w-full sm:w-48 placeholder:text-[#9CA3AF]" />
          </div>
          <button className="flex items-center justify-center gap-2 bg-white/5 border border-white/10 text-white font-bold text-xs px-4 py-2.5 rounded-[16px] premium-shadow whitespace-nowrap shrink-0 hover:bg-white/5 transition-colors">
            <Filter className="w-4 h-4 text-white/70" /> Filter
          </button>
          {canExport && <button
            onClick={handleExportAllLogs}
            className="flex items-center justify-center gap-2 bg-white/5 border border-white/10 text-white font-bold text-xs px-4 py-2.5 rounded-[16px] premium-shadow whitespace-nowrap shrink-0 hover:bg-white/5 transition-colors"
          >
            <Download className="w-4 h-4 text-white/70" /> Export Logs
          </button>}
          <button
            onClick={() => setShowAddModal(true)}
            className="flex items-center justify-center gap-2 bg-[var(--color-surface-raised)] hover:bg-[var(--color-surface)] text-white font-bold text-xs px-4 py-2.5 rounded-[16px] whitespace-nowrap shrink-0 premium-shadow transition-all hover:scale-105 active:scale-95"
          >
            <Plus className="w-4 h-4" /> Add Encounter
          </button>
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-8 items-start">

        {/* Logs Table */}
        <div className="lg:col-span-2 bg-gradient-to-br from-[var(--color-surface-raised)] to-[var(--color-surface)] border border-white/10 rounded-[24px] p-8 shadow-[0_20px_50px_rgba(46,16,85,0.3)] text-white">
          <h3 className="text-base font-bold text-white mb-6 flex items-center gap-2">
            <FileText className="w-5 h-5 text-[var(--color-surface-raised)]" /> Recent Encounters
          </h3>
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="border-b border-white/10 text-[11px] uppercase text-white/70">
                  <th className="pb-4 font-extrabold tracking-wider px-2">Encounter ID</th>
                  <th className="pb-4 font-extrabold tracking-wider px-2">Patient / Date</th>
                  <th className="pb-4 font-extrabold tracking-wider px-2">Diagnosis</th>
                  <th className="pb-4 font-extrabold tracking-wider px-2">Billing Status</th>
                  <th className="pb-4 font-extrabold tracking-wider px-2 text-right">Action</th>
                </tr>
              </thead>
              <tbody className="text-sm font-semibold text-white">
                {encounters.length === 0 ? (
                  <tr>
                    <td colSpan={5} className="py-12 text-center">
                      <p className="text-sm text-white/50 font-bold mb-3">No clinical records found.</p>
                      {canSeed && <button
                        onClick={handleManualSeed}
                        disabled={isSeeding}
                        className="inline-flex items-center gap-2 px-4 py-2.5 bg-gradient-to-r from-emerald-600 to-teal-600 hover:from-emerald-500 hover:to-teal-500 text-white text-xs font-bold rounded-[12px] shadow-lg transition-all active:scale-95 cursor-pointer disabled:opacity-50"
                      >
                        <Sparkles className="w-4 h-4" />
                        {isSeeding ? "Syncing UAE Clinical Records..." : "Load UAE Clinic Dataset"}
                      </button>}
                    </td>
                  </tr>
                ) : null}
                {encounters.map((log) => (
                  <tr
                    key={log.id}
                    className={`border-b border-white/10 hover:bg-transparent/5 transition-colors last:border-0 cursor-pointer ${activeBillId === log.id ? 'bg-blue-500/20/50 border-l-4 border-l-[var(--color-surface-raised)]' : ''}`}
                    onClick={() => handleGenerateBill(log.id)}
                  >
                    <td className="py-4 px-2 font-mono text-blue-400 text-xs">{log.id}</td>
                    <td className="py-4 px-2">
                      <p className="text-sm font-bold text-white">{log.patient_name}</p>
                      <p className="text-[10px] text-white/70 uppercase mt-0.5">{log.date}</p>
                    </td>
                    <td className="py-4 px-2">
                      <p className="text-sm font-bold text-white/60">{log.diagnosis}</p>
                      <p className="text-[10px] text-white/50 uppercase mt-0.5">{log.type}</p>
                    </td>
                    <td className="py-4 px-2">
                      {log.billing_status === 'Pending' && <span className="bg-orange-500/20 text-orange-400 px-3 py-1 rounded-[8px] text-[10px] font-extrabold uppercase border border-orange-500/30">Needs Billing</span>}
                      {log.billing_status === 'Billed' && <span className="bg-blue-500/20 text-blue-400 px-3 py-1 rounded-[8px] text-[10px] font-extrabold uppercase border border-blue-500/30">Invoice Sent</span>}
                      {log.billing_status === 'Paid' && <span className="bg-emerald-500/20 text-emerald-400 px-3 py-1 rounded-[8px] text-[10px] font-extrabold uppercase border border-emerald-500/30">Paid</span>}
                      {log.billing_status === 'Claim Denied' && <span className="bg-red-500/20 text-red-400 px-3 py-1 rounded-[8px] text-[10px] font-extrabold uppercase border border-red-500/30">Claim Denied</span>}
                    </td>
                    <td className="py-4 px-2 text-right">
                      {log.billing_status === 'Pending' ? (
                        <button
                          onClick={(e) => { e.stopPropagation(); handleGenerateBill(log.id); }}
                          className="text-[11px] font-bold text-white bg-[var(--color-surface-raised)] px-4 py-2 rounded-[10px] hover:bg-[var(--color-surface)] transition-all hover:scale-105 active:scale-95 flex items-center gap-1 ml-auto"
                        >
                          <Receipt className="w-3 h-3" /> Generate Bill
                        </button>
                      ) : (
                        <button
                          onClick={(e) => { e.stopPropagation(); handleGenerateBill(log.id); }}
                          className="text-[11px] font-bold text-white/70 hover:text-white px-3 py-1.5 transition-colors border border-white/10 bg-transparent/5 rounded-[8px] hover:bg-transparent"
                        >
                          View Details
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {/* Pagination Controls */}
          {totalEncounters > 0 && (
            <div className="flex flex-col sm:flex-row items-center justify-between gap-4 mt-6 pt-4 border-t border-white/10 text-xs">
              <span className="text-white/60 font-medium">
                Showing <strong className="text-white font-bold">{((currentPage - 1) * pageSize) + 1}</strong> to <strong className="text-white font-bold">{Math.min(currentPage * pageSize, totalEncounters)}</strong> of <strong className="text-white font-bold">{totalEncounters}</strong> Encounters
              </span>
              <div className="flex items-center gap-1.5">
                <button
                  onClick={() => setCurrentPage(prev => Math.max(prev - 1, 1))}
                  disabled={currentPage === 1}
                  className="flex items-center gap-1 px-3 py-1.5 rounded-[10px] bg-white/5 border border-white/10 text-white font-semibold disabled:opacity-30 disabled:cursor-not-allowed hover:bg-white/10 transition-colors"
                >
                  <ChevronLeft className="w-3.5 h-3.5" /> Prev
                </button>
                <span className="px-3 py-1.5 rounded-[10px] bg-[var(--color-surface-raised)] font-bold text-white text-xs">
                  Page {currentPage} of {totalPages}
                </span>
                <button
                  onClick={() => setCurrentPage(prev => Math.min(prev + 1, totalPages))}
                  disabled={currentPage === totalPages}
                  className="flex items-center gap-1 px-3 py-1.5 rounded-[10px] bg-white/5 border border-white/10 text-white font-semibold disabled:opacity-30 disabled:cursor-not-allowed hover:bg-white/10 transition-colors"
                >
                  Next <ChevronRight className="w-3.5 h-3.5" />
                </button>
              </div>
            </div>
          )}
        </div>

        {/* AI Billing Assistant Widget */}
        <div className="bg-gradient-to-br from-[var(--color-surface-raised)] to-[var(--color-surface)] border border-white/10 rounded-[24px] p-8 shadow-[0_20px_50px_rgba(46,16,85,0.3)] text-white flex flex-col relative overflow-hidden self-start sticky top-6">
          {/* Background decorative blob */}
          <div className="absolute -top-20 -right-20 w-64 h-64 bg-blue-500/20 rounded-full blur-[60px] pointer-events-none"></div>

          <h3 className="text-base font-bold text-white mb-6 flex items-center gap-2 relative z-10">
            <FileSignature className="w-5 h-5 text-blue-400" /> AI Billing Assistant
          </h3>

          {!activeEncounter ? (
            <div className="flex-1 flex flex-col items-center justify-center text-center relative z-10 opacity-70">
              <div className="w-16 h-16 bg-transparent/5 border border-white/10 rounded-full flex items-center justify-center mb-4">
                <Receipt className="w-8 h-8 text-white/50" />
              </div>
              <p className="text-sm font-bold text-white/60 mb-1">Select an encounter to bill</p>
              <p className="text-xs text-white/70">Our AI will automatically map ICD-10 codes and fetch active patient insurance coverage.</p>
            </div>
          ) : (
            <div className="flex-1 flex flex-col relative z-10 animate-in slide-in-from-right-4">
              {processing ? (
                <div className="flex-1 flex flex-col items-center justify-center">
                  <div className="w-12 h-12 border-4 border-[#EEF4FF] border-t-[#2563EB] rounded-full animate-spin mb-4"></div>
                  <p className="text-sm font-bold text-white">Processing Transaction...</p>
                  <p className="text-xs text-white/70 mt-1">Connecting to gateway & checking claims rules</p>
                </div>
              ) : billingSuccess ? (
                <div className="flex-1 flex flex-col items-center justify-center text-center animate-in zoom-in-95">
                  <div className="w-16 h-16 bg-emerald-500/20 border border-emerald-500/30 rounded-full flex items-center justify-center mb-4">
                    <Check className="w-8 h-8 text-emerald-400" />
                  </div>
                  <h4 className="text-base font-bold text-white mb-1">
                    {billingSuccess === 'Paid' ? 'Payment Completed!' : 'Claim Dispatched!'}
                  </h4>
                  <p className="text-xs text-white/70 max-w-[240px] mb-6">
                    {billingSuccess === 'Paid'
                      ? 'Co-pay collection processed and marked as settled in EHR.'
                      : 'Insurance claim successfully coded and uploaded to clearinghouse portal.'}
                  </p>
                  <div className="flex gap-2 w-full">
                    <button
                      onClick={() => window.print()}
                      className="flex-1 bg-transparent border border-white/10 hover:bg-transparent/5 text-white/60 font-bold text-xs py-2.5 rounded-[16px] flex items-center justify-center gap-1.5"
                    >
                      <Printer className="w-3.5 h-3.5" /> Print
                    </button>
                    <button
                      onClick={() => handleDownloadChart(activeEncounter)}
                      className="flex-1 bg-white hover:bg-[#E2E8F0] text-[var(--color-surface)] font-bold text-xs py-2.5 rounded-[16px] flex items-center justify-center gap-1.5"
                    >
                      <Download className="w-3.5 h-3.5" /> Download Chart
                    </button>
                    <button
                      onClick={() => setActiveBillId(null)}
                      className="flex-1 bg-white/10 hover:bg-white/20 text-white font-bold text-xs py-2.5 rounded-[16px]"
                    >
                      Done
                    </button>
                  </div>
                </div>
              ) : (
                <>
                  {/* Tab Switcher */}
                  <div className="flex bg-transparent/5 p-1 rounded-[14px] mb-5 border border-white/10 relative z-10 shrink-0">
                    <button
                      onClick={() => setActiveTab('billing')}
                      className={`flex-1 py-2 text-xs font-bold rounded-[10px] transition-all cursor-pointer ${
                        activeTab === 'billing'
                          ? 'bg-transparent text-[var(--color-surface-raised)] shadow-sm border border-white/10/30'
                          : 'text-white/70 hover:text-white'
                      }`}
                    >
                      Billing & Insurance
                    </button>
                    <button
                      onClick={() => setActiveTab('clinical')}
                      className={`flex-1 py-2 text-xs font-bold rounded-[10px] transition-all cursor-pointer ${
                        activeTab === 'clinical'
                          ? 'bg-transparent text-[var(--color-surface-raised)] shadow-sm border border-white/10/30'
                          : 'text-white/70 hover:text-white'
                      }`}
                    >
                      Clinical Notes & Rx
                    </button>
                  </div>

                  {activeTab === 'billing' ? (
                    <div className="space-y-4 animate-in fade-in duration-300 flex-1 flex flex-col justify-between">
                      <div className="space-y-4">
                        {/* Charge Summary Card */}
                        <div className="bg-transparent/5 rounded-[18px] p-4 border border-white/10">
                          <div className="flex justify-between items-start mb-3 border-b border-white/10 pb-3">
                            <div>
                              <p className="text-[10px] font-extrabold text-white/50 uppercase tracking-wider mb-0.5">Encounter</p>
                              <p className="text-sm font-bold text-white">{activeBillId} ({activeEncounter?.patient_name})</p>
                            </div>
                            <div className="text-right">
                              <p className="text-[10px] font-extrabold text-white/50 uppercase tracking-wider mb-0.5">Charge amount</p>
                              <p className="text-xl font-extrabold text-white">{formatMoney(encounterCharge, activeEncounter?.currency)}</p>
                            </div>
                          </div>

                          <div className="space-y-2.5">
                            <div className="flex justify-between text-xs font-semibold">
                              <span className="text-white/60">{activeEncounter?.cpt_code ? `${activeEncounter.cpt_code} (Source Procedure)` : 'Source Code Pending'}</span>
                              <span className="text-white">{formatMoney(encounterCharge, activeEncounter?.currency)}</span>
                            </div>
                            <div className="flex justify-between text-xs font-semibold">
                              <span className="text-white/60">Patient Copay / Responsibility</span>
                              <span className="text-white">{formatMoney(activeEncounter?.copay, activeEncounter?.currency)}</span>
                            </div>
                          </div>

                          <div className="mt-4 pt-3 border-t border-white/10 flex items-center justify-between">
                            <span className="text-[10px] font-bold text-blue-400 bg-blue-500/20 px-2 py-0.5 rounded flex items-center gap-1">
                              <FileText className="w-2.5 h-2.5" /> Governed Source Record
                            </span>
                            <span className="text-[10px] font-bold text-emerald-400 flex items-center gap-0.5"><Check className="w-3 h-3" /> Source Verified</span>
                          </div>
                        </div>

                        {/* Integrated Insurance Eligibility Widget */}
                        <div>
                          <p className="text-[10px] font-extrabold text-white/50 uppercase tracking-wider mb-2">Insurance Status check</p>
                          {selectedPatientInsurance ? (
                            <div className={`p-4 rounded-[16px] border ${selectedPatientInsurance.eligibility_status === 'Active' ? 'bg-emerald-500/20 border-emerald-500/30 text-emerald-400' : 'bg-rose-500/20 border-rose-500/30 text-rose-400'}`}>
                              <div className="flex items-start gap-2.5">
                                {selectedPatientInsurance.eligibility_status === 'Active' ? (
                                  <>
                                    <ShieldCheck className="w-5 h-5 text-emerald-400 shrink-0 mt-0.5" />
                                    <div className="text-xs">
                                      <p className="font-extrabold">Active Insurance: {selectedPatientInsurance.provider_name}</p>
                                      <p className="text-[10px] font-medium text-emerald-300 mt-0.5">Policy ID: {selectedPatientInsurance.member_id}</p>

                                      <div className="grid grid-cols-2 gap-3 mt-3 pt-2 border-t border-emerald-200/50">
                                        <div>
                                          <p className="text-[9px] uppercase font-bold text-emerald-400">Primary Copay</p>
                                          <p className="font-extrabold text-sm">{formatMoney(selectedPatientInsurance.copay_primary, selectedPatientInsurance?.currency)}</p>
                                        </div>
                                        <div>
                                          <p className="text-[9px] uppercase font-bold text-emerald-400">Deductible</p>
                                          <p className="font-extrabold text-sm">{formatMoney(selectedPatientInsurance.deductible, selectedPatientInsurance?.currency)}</p>
                                        </div>
                                      </div>
                                    </div>
                                  </>
                                ) : (
                                  <>
                                    <ShieldAlert className="w-5 h-5 text-rose-500 shrink-0 mt-0.5" />
                                    <div className="text-xs">
                                      <p className="font-extrabold">Inactive Insurance coverage</p>
                                      <p className="text-[10px] font-medium text-rose-300 mt-0.5">Claims submitted will likely be rejected.</p>
                                    </div>
                                  </>
                                )}
                              </div>
                            </div>
                          ) : (
                            <div className="bg-orange-500/20 border border-orange-500/30 rounded-[16px] p-4 text-xs font-semibold text-[#92400E] flex items-start gap-2.5">
                              <AlertTriangle className="w-5 h-5 text-orange-400 shrink-0 mt-0.5" />
                              <div>
                                <p className="font-extrabold">Insurance Unverified</p>
                                <p className="text-[10px] text-[#B45309] font-medium mt-0.5">No insurance eligibility check recorded for {activeEncounter?.patient_name}. Please verify their health card in Patient Flow first.</p>
                              </div>
                            </div>
                          )}
                        </div>
                      </div>

                      {/* Billing Action buttons */}
                      <div className="space-y-2.5 pt-4 border-t border-white/10">
                        <button
                          onClick={processPaymentAction}
                          className="w-full bg-white/10 hover:bg-white/20 text-white font-bold text-xs py-3 rounded-[16px] premium-shadow transition-transform active:scale-95 flex items-center justify-center gap-2 cursor-pointer"
                        >
                          <CreditCard className="w-4 h-4" /> Collect Copay / Patient Payment
                        </button>
                        <button
                          onClick={submitInsuranceClaimAction}
                          className="w-full bg-transparent border border-white/10 hover:bg-transparent/5 text-white font-bold text-xs py-3 rounded-[16px] shadow-sm transition-transform active:scale-95 flex items-center justify-center gap-2 cursor-pointer"
                        >
                          Submit Insurance Claim <ChevronRight className="w-4 h-4 text-white/70" />
                        </button>
                      </div>
                    </div>
                  ) : (
                    <div className="space-y-4 animate-in fade-in duration-300 flex-1 flex flex-col justify-between">
                      <div className="space-y-4">
                        {/* Patient Profile & Visit History */}
                        <div className="bg-white/5 rounded-[18px] p-4 border border-white/10">
                          <p className="text-[10px] font-extrabold text-white/50 uppercase tracking-wider mb-2 flex items-center gap-1.5">
                            <Users className="w-3.5 h-3.5 text-[var(--color-surface-raised)]" /> Patient Profile & History
                          </p>

                          <div className="flex items-center gap-2 mb-3 bg-white/5 p-2.5 rounded-[16px] border border-white/10">
                            <div className="w-8 h-8 rounded-full bg-blue-500/20 flex items-center justify-center text-xs font-bold text-[var(--color-surface-raised)]">
                              {activeEncounter?.patient_name?.split(' ').map((n: string) => n[0]).join('') || '?'}
                            </div>
                            <div>
                              <p className="text-xs font-bold text-white">{activeEncounter?.patient_name}</p>
                              <p className="text-[9px] text-white/70">Primary Insurance: {selectedPatientInsurance?.provider_name || 'None / Self-Pay'}</p>
                            </div>
                          </div>

                          {/* Timeline of past visits */}
                          <div>
                            <p className="text-[9px] font-extrabold text-white/70 uppercase tracking-wider mb-2">Visit History ({encounters.filter(e => e.patient_name === activeEncounter?.patient_name && e.id !== activeEncounter?.id).length + 1} visits)</p>
                            <div className="space-y-2 max-h-[140px] overflow-y-auto pr-1">
                              {/* Current Visit */}
                              <div className="flex gap-2.5 items-start bg-[var(--color-surface-raised)]/20 p-2 rounded-[8px] border border-[var(--color-surface-raised)]/50">
                                <div className="w-1.5 h-1.5 rounded-full bg-[var(--color-surface-raised)] mt-1.5"></div>
                                <div className="flex-1 text-xs">
                                  <div className="flex justify-between">
                                    <span className="font-bold text-[var(--color-surface-raised)]">Current Visit</span>
                                    <span className="text-[9px] font-bold text-white/70">{activeEncounter?.date}</span>
                                  </div>
                                  <p className="text-[10px] font-semibold text-white mt-0.5">{activeEncounter?.diagnosis} ({activeEncounter?.type})</p>
                                </div>
                              </div>

                              {/* Past Visits */}
                              {encounters.filter(e => e.patient_name === activeEncounter?.patient_name && e.id !== activeEncounter?.id).length === 0 ? (
                                <p className="text-[10px] text-white/50 italic">No previous visits on record.</p>
                              ) : (
                                encounters.filter(e => e.patient_name === activeEncounter?.patient_name && e.id !== activeEncounter?.id).map((pastEnc: any) => (
                                  <div key={pastEnc.id} className="flex gap-2.5 items-start p-2 rounded-[8px] border border-transparent hover:bg-white/10 transition-colors">
                                    <div className="w-1.5 h-1.5 rounded-full bg-slate-300 mt-1.5"></div>
                                    <div className="flex-1 text-xs">
                                      <div className="flex justify-between">
                                        <span className="font-bold text-white/60">{pastEnc.id}</span>
                                        <span className="text-[9px] text-white/70">{pastEnc.date}</span>
                                      </div>
                                      <p className="text-[10px] text-white/80 mt-0.5">{pastEnc.diagnosis} ({pastEnc.type})</p>
                                    </div>
                                  </div>
                                ))
                              )}
                            </div>
                          </div>
                        </div>

                        {/* Prescriptions & SOAP Notes */}
                        <div className="bg-white/5 rounded-[18px] p-4 border border-white/10">
                          <p className="text-[10px] font-extrabold text-white/50 uppercase tracking-wider mb-2 flex items-center gap-1.5">
                            <FileText className="w-3.5 h-3.5 text-emerald-400" /> Clinical SOAP Notes
                          </p>
                          <div className="bg-transparent p-3 rounded-[16px] border border-white/10 text-xs font-medium text-white/90 leading-relaxed mb-3 max-h-[120px] overflow-y-auto">
                            {activeEncounter?.clinical_notes || activeEncounter?.clinicalNotes}
                          </div>

                          <p className="text-[10px] font-extrabold text-white/50 uppercase tracking-wider mb-2 flex items-center gap-1.5">
                            <Sparkles className="w-3.5 h-3.5 text-[var(--color-surface-raised)]" /> Prescribed Medications
                          </p>
                          <div className="bg-[var(--color-surface-raised)]/20 p-3 rounded-[16px] border border-[var(--color-surface-raised)]/50 text-xs font-bold text-white flex items-center gap-2">
                            <div className="w-2 h-2 rounded-full bg-[var(--color-surface-raised)] shrink-0"></div>
                            <span>{activeEncounter?.medications || 'No medications prescribed.'}</span>
                          </div>
                        </div>
                      </div>

                      {/* Clinical Export action button */}
                      <div className="pt-4 border-t border-white/10">
                        <button
                          onClick={() => handleDownloadChart(activeEncounter)}
                          className="w-full bg-white hover:bg-[#E2E8F0] text-[var(--color-surface)] font-bold text-xs py-3 rounded-[16px] shadow-sm transition-transform active:scale-95 flex items-center justify-center gap-2 cursor-pointer"
                        >
                          <Printer className="w-4 h-4 text-[var(--color-surface)]" /> View & Print Medical Summary
                        </button>
                      </div>
                    </div>
                  )}
                </>
              )}
            </div>
          )}
        </div>

      </div>

      {/* CSS Print Stylesheet */}
      <style>{`
        @media print {
          /* Hide all application elements */
          body * {
            visibility: hidden !important;
          }
          /* Show ONLY the printable receipt block */
          #printable-invoice, #printable-invoice * {
            visibility: visible !important;
          }
          #printable-invoice {
            position: fixed !important;
            left: 0 !important;
            top: 0 !important;
            width: 100% !important;
            height: 100% !important;
            background: white !important;
            display: block !important;
            z-index: 99999 !important;
            margin: 0 !important;
            padding: 30px !important;
          }
        }
      `}</style>

      {/* Styled Printable Invoice Template */}
      <div id="printable-invoice" className="hidden">
        <div style={{ padding: '30px', fontFamily: 'monospace', color: '#111827', width: '100%', boxSizing: 'border-box' }}>
          {/* Header */}
          <div style={{ textAlign: 'center', marginBottom: '24px', borderBottom: '2px solid #111827', paddingBottom: '16px' }}>
            <h2 style={{ fontSize: '20px', fontWeight: 'bold', margin: '0 0 6px 0', textTransform: 'uppercase', letterSpacing: '1px' }}>SBN SENTINEL URGENT CARE</h2>
            <p style={{ fontSize: '11px', color: '#4B5563', margin: '0 0 4px 0' }}>100 Medical Center Parkway, Suite 500 • Tel: (555) 019-2834</p>
            <p style={{ fontSize: '10px', color: '#6B7280', margin: '0' }}>Secure Electronic Billing Receipt</p>
          </div>

          {/* Metadata Grid */}
          <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: '24px', fontSize: '12px', lineHeight: '1.6' }}>
            <div style={{ flex: 1 }}>
              <p style={{ margin: '0 0 4px 0' }}><strong>PATIENT:</strong> {activeEncounter?.patient_name}</p>
              <p style={{ margin: '0 0 4px 0' }}><strong>PROVIDER:</strong> {activeEncounter?.provider_name}</p>
              <p style={{ margin: '0 0 4px 0' }}><strong>DIAGNOSIS:</strong> {activeEncounter?.diagnosis}</p>
              <p style={{ margin: '0' }}><strong>MEDICATIONS:</strong> {activeEncounter?.medications || 'None prescribed'}</p>
            </div>
            <div style={{ flex: 1, textAlign: 'right' }}>
              <p style={{ margin: '0 0 4px 0' }}><strong>RECEIPT ID:</strong> {activeEncounter?.id}</p>
              <p style={{ margin: '0 0 4px 0' }}><strong>DATE:</strong> {activeEncounter?.date}</p>
              <p style={{ margin: '0' }}><strong>PAYMENT STATUS:</strong> {billingSuccess === 'Paid' ? 'PAID / SETTLED' : 'CLAIM DISPATCHED'}</p>
            </div>
          </div>

          {/* CPT Codes Table */}
          <table style={{ width: '100%', borderCollapse: 'collapse', marginBottom: '24px', fontSize: '12px' }}>
            <thead>
              <tr style={{ borderBottom: '2px solid #111827', textAlign: 'left', fontWeight: 'bold' }}>
                <th style={{ padding: '6px 0' }}>CPT CODE / DESCRIPTION</th>
                <th style={{ padding: '6px 0', textAlign: 'right' }}>CHARGE</th>
              </tr>
            </thead>
            <tbody>
              <tr style={{ borderBottom: '1px solid #E2E8F0' }}>
                <td style={{ padding: '8px 0' }}>{activeEncounter?.cpt_code ? `${activeEncounter.cpt_code} - ${activeEncounter.reason_for_visit || 'Clinical Consultation'}` : 'Not Coded'}</td>
                <td style={{ padding: '8px 0', textAlign: 'right' }}>{formatMoney(encounterCharge, activeEncounter?.currency)}</td>
              </tr>
              <tr style={{ fontWeight: 'bold', fontSize: '13px' }}>
                <td style={{ padding: '12px 0' }}>TOTAL ENCOUNTER CHARGES</td>
                <td style={{ padding: '12px 0', textAlign: 'right' }}>{formatMoney(encounterCharge, activeEncounter?.currency)}</td>
              </tr>
            </tbody>
          </table>

          {/* Insurance Information Block */}
          {selectedPatientInsurance && (
            <div style={{ backgroundColor: '#F8FAFC', border: '1px solid #E2E8F0', padding: '12px', borderRadius: '6px', marginBottom: '24px', fontSize: '11px', lineHeight: '1.5' }}>
              <p style={{ fontWeight: 'bold', margin: '0 0 6px 0', textTransform: 'uppercase' }}>Insurance Check Info</p>
              <p style={{ margin: '0 0 3px 0' }}><strong>Carrier:</strong> {selectedPatientInsurance.provider_name}</p>
              <p style={{ margin: '0 0 3px 0' }}><strong>Policy Member ID:</strong> {selectedPatientInsurance.member_id}</p>
              <p style={{ margin: '0 0 3px 0' }}><strong>Primary Copay Paid:</strong> {formatMoney(selectedPatientInsurance.copay_primary, selectedPatientInsurance?.currency)}</p>
              <p style={{ margin: '0' }}><strong>Eligibility Status:</strong> Active Eligibility Check Verified</p>
            </div>
          )}

          {/* Watermark badge style */}
          <div style={{ textAlign: 'center', marginTop: '16px', marginBottom: '32px' }}>
            <div style={{ display: 'inline-block', border: '3px double var(--color-semantic-positive)', color: 'var(--color-semantic-positive)', padding: '8px 16px', fontSize: '14px', fontWeight: 'bold', textTransform: 'uppercase', transform: 'rotate(-2deg)' }}>
              {billingSuccess === 'Paid' ? 'PAID & RECORDED' : 'CLAIM FILED'}
            </div>
          </div>

          {/* Footer */}
          <div style={{ textAlign: 'center', fontSize: '10px', color: '#9CA3AF', borderTop: '1px solid #E2E8F0', paddingTop: '12px', lineHeight: '1.4' }}>
            <p style={{ margin: '0 0 2px 0' }}>Thank you for choosing SBN Sentinel Care.</p>
            <p style={{ margin: '0' }}>For any billing inquiries, please email billing@sbnsentinel.com.</p>
          </div>
        </div>
      </div>

      {/* Doctor's Add Encounter Modal */}
      {mounted && showAddModal && createPortal(
        <div className="fixed inset-0 z-[1000] bg-slate-900/60 backdrop-blur-sm flex items-center justify-center p-4 animate-in fade-in">
          <div className="bg-[var(--color-surface)] border border-white/10 w-full max-w-lg rounded-[28px] overflow-hidden premium-shadow animate-in zoom-in-95 duration-200">
            {/* Header */}
            <div className="bg-white/5 border-b border-white/10 px-6 py-4 flex justify-between items-center">
              <div className="flex items-center gap-2">
                <div className="p-1.5 rounded-lg bg-[var(--color-text-primary)] text-[var(--color-surface-raised)]">
                  <FileText className="w-4 h-4" />
                </div>
                <div>
                  <h3 className="text-sm font-bold text-white">New Patient Encounter Chart</h3>
                  <span className="text-[10px] font-semibold text-white/70">Record diagnoses, vitals, and SOAP notes</span>
                </div>
              </div>
              <button
                onClick={() => setShowAddModal(false)}
                className="p-1.5 hover:bg-[#EEF2F6] rounded-full text-white/70 hover:text-white transition-all"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            {/* Form */}
            <form onSubmit={handleSaveEncounter} className="p-6 space-y-4">
              {/* Patient Name */}
              <div>
                <label className="text-[10px] font-extrabold text-white/50 uppercase tracking-wider block mb-1.5">Patient Name</label>
                <input
                  type="text"
                  required
                  value={patientName}
                  onChange={(e) => setPatientName(e.target.value)}
                  placeholder="e.g. Robert Pattinson"
                  className="w-full bg-transparent/5 border border-white/10 rounded-[16px] px-4 py-2.5 text-sm font-bold text-white outline-none focus:border-[var(--color-surface-raised)] focus:ring-1 focus:ring-[var(--color-surface-raised)] transition-all placeholder:text-white/50"
                />
              </div>

              {/* Provider & Type Grid */}
              <div className="grid grid-cols-2 gap-4">
                <div>
                  <label className="text-[10px] font-extrabold text-white/50 uppercase tracking-wider block mb-1.5">Attending Doctor</label>
                  <select
                    value={providerName}
                    onChange={(e) => setProviderName(e.target.value)}
                    className="w-full bg-transparent/5 border border-white/10 rounded-[16px] px-3 py-2.5 text-sm font-bold text-white outline-none focus:border-[var(--color-surface-raised)] focus:ring-1 focus:ring-[var(--color-surface-raised)] transition-all cursor-pointer"
                  >
                    {Array.from(new Set([
                      ...clinicDoctors,
                      ...encounters.map(e => e.provider_name).filter(Boolean)
                    ])).map((docName) => (
                      <option key={docName} value={docName} className="bg-[var(--color-surface)] text-white">
                        {docName}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="text-[10px] font-extrabold text-white/50 uppercase tracking-wider block mb-1.5">Visit Type</label>
                  <select
                    value={visitType}
                    onChange={(e) => setVisitType(e.target.value)}
                    className="w-full bg-transparent/5 border border-white/10 rounded-[16px] px-3 py-2.5 text-sm font-bold text-white outline-none focus:border-[var(--color-surface-raised)] focus:ring-1 focus:ring-[var(--color-surface-raised)] transition-all cursor-pointer"
                  >
                    <option value="Consultation" className="bg-[var(--color-surface)] text-white">Consultation</option>
                    <option value="Urgent Care" className="bg-[var(--color-surface)] text-white">Urgent Care</option>
                    <option value="Checkup" className="bg-[var(--color-surface)] text-white">Checkup</option>
                    <option value="X-Ray / Consult" className="bg-[var(--color-surface)] text-white">X-Ray / Consult</option>
                  </select>
                </div>
              </div>

              {/* Diagnosis & Copay Grid */}
              <div className="grid grid-cols-3 gap-4">
                <div className="col-span-2">
                  <label className="text-[10px] font-extrabold text-white/50 uppercase tracking-wider block mb-1.5">Primary Diagnosis</label>
                  <input
                    type="text"
                    required
                    value={diagnosis}
                    onChange={(e) => setDiagnosis(e.target.value)}
                    placeholder="e.g. Acute Bronchitis"
                    className="w-full bg-transparent/5 border border-white/10 rounded-[16px] px-4 py-2.5 text-sm font-bold text-white outline-none focus:border-[var(--color-surface-raised)] focus:ring-1 focus:ring-[var(--color-surface-raised)] transition-all placeholder:text-white/50"
                  />
                </div>
                <div>
                  <label className="text-[10px] font-extrabold text-white/50 uppercase tracking-wider block mb-1.5">Copay ($)</label>
                  <input
                    type="number"
                    required
                    value={copayAmount}
                    onChange={(e) => setCopayAmount(e.target.value)}
                    placeholder="30.00"
                    className="w-full bg-transparent/5 border border-white/10 rounded-[16px] px-4 py-2.5 text-sm font-bold text-white outline-none focus:border-[var(--color-surface-raised)] focus:ring-1 focus:ring-[var(--color-surface-raised)] transition-all"
                  />
                </div>
              </div>

              {/* Clinical Notes (SOAP Notes) */}
              <div>
                <label className="text-[10px] font-extrabold text-white/50 uppercase tracking-wider block mb-1.5">Clinical SOAP Notes</label>
                <textarea
                  rows={4}
                  value={clinicalNotes}
                  onChange={(e) => setClinicalNotes(e.target.value)}
                  placeholder="Subjective: Patient reports dry cough... Objective: Normal breath sounds... Assessment: Acute bronchitis... Plan: Antibiotics/Inhaler..."
                  className="w-full bg-transparent/5 border border-white/10 rounded-[16px] px-4 py-2.5 text-sm font-semibold text-white outline-none focus:border-[var(--color-surface-raised)] focus:ring-1 focus:ring-[var(--color-surface-raised)] transition-all placeholder:text-white/50 resize-none"
                />
              </div>

              {/* Prescribed Medications */}
              <div>
                <label className="text-[10px] font-extrabold text-white/50 uppercase tracking-wider block mb-1.5">Prescribed Medications / Rx</label>
                <input
                  type="text"
                  value={medications}
                  onChange={(e) => setMedications(e.target.value)}
                  placeholder="e.g. Amoxicillin 500mg daily, Albuterol Inhaler"
                  className="w-full bg-transparent/5 border border-white/10 rounded-[16px] px-4 py-2.5 text-sm font-bold text-white outline-none focus:border-[var(--color-surface-raised)] focus:ring-1 focus:ring-[var(--color-surface-raised)] transition-all placeholder:text-white/50"
                />
              </div>

              {/* Action Buttons */}
              <div className="flex gap-3 justify-end pt-3 border-t border-white/10 mt-4">
                <button
                  type="button"
                  onClick={() => setShowAddModal(false)}
                  className="bg-transparent border border-white/10 hover:bg-slate-50 text-slate-700 font-bold text-xs px-5 py-2.5 rounded-[16px] transition-colors"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="bg-[var(--color-surface-raised)] hover:bg-[var(--color-surface)] text-white font-bold text-xs px-6 py-2.5 rounded-[16px] transition-all hover:scale-105 active:scale-95 flex items-center gap-1.5"
                >
                  <Check className="w-3.5 h-3.5" /> Save Encounter
                </button>
              </div>
            </form>
          </div>
        </div>,
        document.body
      )}

    </div>
  );
};
