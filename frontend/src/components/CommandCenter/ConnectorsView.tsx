import { fetchWithAuth } from '@/utils/fetchWithAuth';
import React, { useState, useEffect } from 'react';
import { Plus, Database, Phone, Mail, FileText, CheckCircle2, RefreshCw, AlertTriangle, CreditCard, Video, Activity, Server, Clock, Trash2, ShieldCheck, Key, X, ShieldAlert } from 'lucide-react';
import { useSelector } from 'react-redux';
import { RootState } from '@/store';

export const ConnectorsView: React.FC = () => {
  const events = useSelector((state: RootState) => state.signals.events);
  const [pulse, setPulse] = useState(false);
  
  // State for connectors loaded from backend
  const [connectors, setConnectors] = useState<any[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [syncingId, setSyncingId] = useState<string | null>(null);
  
  // Modal states
  const [isAddModalOpen, setIsAddModalOpen] = useState(false);
  const [selectedSystem, setSelectedSystem] = useState<string | null>(null);
  
  const [clinics, setClinics] = useState<Array<{ id: string; name: string }>>([]);
  const [clinicId, setClinicId] = useState('');
  // New connector form state
  const [connName, setConnName] = useState('');
  const [connType, setConnType] = useState('EHR System');

  const [clientId, setClientId] = useState('');
  const [apiEndpoint, setApiEndpoint] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [connectError, setConnectError] = useState<string | null>(null);
  
  const [detailsModalData, setDetailsModalData] = useState<any>(null);
  const [disconnectingConnector, setDisconnectingConnector] = useState<any | null>(null);

  // Helper to map connector name/type to appropriate Lucide icons and colors
  const getIconAndStyle = (name: string, type: string) => {
    const lowerName = name.toLowerCase();
    if (lowerName.includes('practice fusion')) {
      return { Icon: Database, color: 'text-emerald-400', bg: 'bg-emerald-500/20' };
    } else if (lowerName.includes('twilio')) {
      return { Icon: Phone, color: 'text-blue-400', bg: 'bg-blue-500/20' };
    } else if (lowerName.includes('gmail') || lowerName.includes('outlook') || lowerName.includes('workspace')) {
      return { Icon: Mail, color: 'text-orange-400', bg: 'bg-orange-500/20' };
    } else if (lowerName.includes('stripe')) {
      return { Icon: CreditCard, color: 'text-[var(--color-accent)]', bg: 'bg-[var(--color-accent)]/20' };
    } else if (lowerName.includes('zoom')) {
      return { Icon: Video, color: 'text-sky-400', bg: 'bg-sky-500/20' };
    } else if (lowerName.includes('kareo')) {
      return { Icon: FileText, color: 'text-red-400', bg: 'bg-red-500/20' };
    }
    
    // Fallbacks based on type
    if (type.includes('EHR')) {
      return { Icon: Database, color: 'text-emerald-400', bg: 'bg-emerald-500/20' };
    } else if (type.includes('Billing')) {
      return { Icon: CreditCard, color: 'text-[var(--color-accent)]', bg: 'bg-[var(--color-accent)]/20' };
    } else if (type.includes('Voice') || type.includes('SMS')) {
      return { Icon: Phone, color: 'text-blue-400', bg: 'bg-blue-500/20' };
    }
    
    return { Icon: Server, color: 'text-purple-400', bg: 'bg-purple-500/20' };
  };

  // Fetch connectors from backend
  const fetchConnectors = async () => {
    try {
      setIsLoading(true);
      const response = await fetchWithAuth(`${process.env.NEXT_PUBLIC_BACKEND_URL}/api/v1/reality/health`);
      if (response.ok) {
        const data = await response.json();
        const labels: Record<string, string> = {
          verified: 'Connected', stale: 'Check expired', failed: 'Check failed',
          draft: 'Draft', registered_unverified: 'Not verified',
        };
        setConnectors(data.map((item: { verification?: string }) => ({
          ...item, status: labels[item.verification || ''] || 'Not verified',
        })));
      }
    } catch (error) {
      console.error("Failed to fetch connectors health from backend:", error);
    } finally {
      setIsLoading(false);
    }
  };

  useEffect(() => {
    fetchConnectors();
    fetchWithAuth('/api/v1/clinics/').then(r => r.json()).then(rows => {
      const active = rows.filter((row: { status: string }) => row.status === 'Active');
      setClinics(active);
      if (active.length === 1) setClinicId(active[0].id);
    }).catch(() => setConnectError('Could not load clinics.'));
  }, []);

  useEffect(() => {
    setPulse(true);
    const t = setTimeout(() => setPulse(false), 500);
    return () => clearTimeout(t);
  }, [events.length]);

  // Handle Sync action
  const handleSync = async (id: string) => {
    try {
      setSyncingId(id);
      const response = await fetchWithAuth(`${process.env.NEXT_PUBLIC_BACKEND_URL}/api/v1/reality/sync`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ connector_id: id })
      });
      if (response.ok) {
        await fetchConnectors();
      }
    } catch (error) {
      setConnectError(error instanceof Error ? error.message : 'Sync failed.');
    } finally {
      setSyncingId(null);
    }
  };

  const verifyConnection = async (id: string) => {
    try {
      await fetchWithAuth(`/api/v1/reality/verify/${encodeURIComponent(id)}`, { method: 'POST' });
      setConnectError(null);
      await fetchConnectors();
    } catch (error) {
      setConnectError(error instanceof Error ? error.message : 'Could not verify this connection.');
    }
  };

  // Handle Disconnect action
  const handleDisconnect = async (id: string) => {
    try {
      const response = await fetchWithAuth(`${process.env.NEXT_PUBLIC_BACKEND_URL}/api/v1/reality/disconnect/${id}`, {
        method: 'DELETE'
      });
      if (response.ok) {
        await fetchConnectors();
        setDisconnectingConnector(null);
      }
    } catch (error) {
      console.error("Failed to disconnect connector:", error);
    }
  };

  // Open add system credentials form
  const handleSelectSystem = (systemName: string) => {
    setSelectedSystem(systemName);
    setConnName(systemName);
    if (systemName.includes('EHR') || systemName.includes('Epic') || systemName.includes('Cerner')) {
      setConnType('EHR System');
    } else if (systemName.includes('Athena')) {
      setConnType('EHR API');
    } else if (systemName.includes('Salesforce')) {
      setConnType('CRM Platform');
    } else {
      setConnType('Custom Integration');
    }
    setClientId('');
    setApiEndpoint('');
    
    setConnectError(null);
  };

  // Handle connection submit
  const handleConnectSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setIsSubmitting(true);
    try {
      const generatedId = `conn_${connName.toLowerCase().replace(/[^a-z0-9]/g, '_')}_${Date.now().toString().slice(-4)}`;
      const response = await fetchWithAuth(`${process.env.NEXT_PUBLIC_BACKEND_URL}/api/v1/reality/connect`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          id: generatedId,
          clinic_id: clinicId,
          name: connName,
          type: connType,
          vendor_id: connName.toLowerCase().replace(/ /g, '_'),
          config: {
            base_url: apiEndpoint,
            client_id: clientId,
            endpoint: apiEndpoint
          }
        })
      });

      if (response.ok) {
        setIsAddModalOpen(false);
            setClientId('');
        setApiEndpoint('');
        fetchConnectors();
      } else {
        const errorData = await response.json();
        setConnectError(errorData.detail || 'Failed to connect.');

      }
    } catch (error) {
      setConnectError(error instanceof Error ? error.message : 'Registration failed.');

    } finally {
      setIsSubmitting(false);
    }
  };

  // Count helper
  const connectedCount = connectors.filter(c => c.status === 'Connected').length;
  const syncingCount = connectors.filter(c => c.status === 'Syncing').length;
  const attentionCount = connectors.filter(c => ['Check expired', 'Check failed'].includes(c.status)).length;

  return (
    <div className="animate-in fade-in duration-500 max-w-[1600px] mx-auto space-y-8">
      
      {/* Header */}
      <div className="flex flex-col md:flex-row md:items-end justify-between gap-4 md:gap-0">
        <div>
          <h2 className="text-3xl font-extrabold text-white mb-1">Connections & Connectors</h2>
          <p className="text-sm text-white/70 font-medium">Manage connected health systems, voice gateways, and billing APIs.</p>
        </div>
        <button 
          onClick={() => {
            setSelectedSystem(null);
            setConnectError(null);
            setIsAddModalOpen(true);
          }}
          className="flex items-center gap-2 bg-gradient-to-r from-[var(--color-surface-raised)] to-[var(--color-surface)] hover:from-[var(--color-surface)] hover:to-[#6D28D9] text-white font-bold px-6 py-3 rounded-[14px] transition-transform active:scale-95 shadow-[0_4px_14px_rgba(79,70,229,0.3)]"
        >
          <Plus className="w-4 h-4" /> Add Integration
        </button>
      </div>

      {connectError && !isAddModalOpen && <p role="alert">{connectError}</p>}

      {/* Top Stats */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4 lg:gap-6">
        {[
          { title: 'Connected Systems', value: isLoading ? '...' : `${connectedCount}`, color: 'blue', line: 'var(--color-accent)' },
          { title: 'Registered Systems', value: isLoading ? '...' : `${connectors.filter(c => c.verification !== 'draft').length}`, color: 'green', line: 'var(--color-semantic-positive)' },
          { title: 'Syncing', value: isLoading ? '...' : `${syncingCount}`, color: 'orange', line: 'var(--color-semantic-attention)' },
          { title: 'Offline / Needs Alert', value: isLoading ? '...' : `${attentionCount}`, color: 'red', line: 'var(--color-semantic-critical)' },
        ].map((stat, i) => (
          <div key={i} className="bg-gradient-to-br from-[var(--color-surface-raised)] to-[var(--color-surface)] border border-white/10 rounded-[24px] p-6 shadow-[0_20px_50px_rgba(46,16,85,0.3)] card-hover flex justify-between items-center text-white transition-all duration-300">
            <div>
              <p className="text-[11px] text-white/70 uppercase font-extrabold tracking-widest mb-1">{stat.title}</p>
              <p className="text-[28px] font-extrabold text-white">{stat.value}</p>
            </div>
            <div className="w-12 h-8 opacity-70">
              <svg viewBox="0 0 100 40" className="w-full h-full preserve-aspect-ratio-none">
                <path d="M0,20 C20,10 40,30 60,15 C80,25 100,5 100,5" fill="none" stroke={stat.line} strokeWidth="3" strokeLinecap="round" />
              </svg>
            </div>
          </div>
        ))}
      </div>

      {/* Grid */}
      {isLoading ? (
        <div className="flex items-center justify-center py-20">
          <div className="w-12 h-12 border-4 border-[#EEF4FF] border-t-[var(--color-surface-raised)] rounded-full animate-spin mb-4"></div>
          <span className="ml-4 font-bold text-white/70">Synchronizing connector status...</span>
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-6">
          {connectors.map((conn, idx) => {
            const { Icon, color, bg } = getIconAndStyle(conn.name, conn.type);
            const isThisSyncing = syncingId === conn.id || conn.status === 'Syncing';

            return (
              <div key={conn.id} className={`bg-gradient-to-br from-[var(--color-surface-raised)] to-[var(--color-surface)] border border-white/10 rounded-[24px] p-6 shadow-[0_20px_50px_rgba(46,16,85,0.3)] card-hover flex flex-col justify-between group transition-all duration-500 text-white ${pulse && idx === (events.length % 6) ? 'scale-[1.02] ring-2 ring-white/30 shadow-lg' : ''}`}>
                <div className="flex justify-between items-start mb-6">
                  <div className="flex items-center gap-4">
                    <div className={`p-4 ${bg} rounded-[16px]`}>
                      <Icon className={`w-6 h-6 ${color} ${pulse && idx === (events.length % 6) ? 'animate-bounce' : ''}`} />
                    </div>
                    <div>
                      <h3 className="font-extrabold text-white text-lg mb-0.5">{conn.name}</h3>
                      <p className="text-xs text-white/70 font-bold">{conn.type}</p>
                    </div>
                  </div>
                  
                  {/* Action Buttons */}
                  <div className="flex items-center gap-1 opacity-0 group-hover:opacity-100 transition-opacity">
                    <button 
                      onClick={() => handleSync(conn.id)}
                      disabled={isThisSyncing}
                      title="Sync Now"
                      className="p-2 hover:bg-white/10 rounded-full text-white/50 hover:text-white transition-colors"
                    >
                      <RefreshCw className={`w-4 h-4 ${isThisSyncing ? 'animate-spin text-[var(--color-semantic-attention)]' : ''}`} />
                    </button>
                    <button 
                      onClick={() => setDisconnectingConnector(conn)}
                      title="Disconnect Connector"
                      className="p-2 hover:bg-rose-500/20 rounded-full text-rose-400 hover:text-rose-300 transition-colors"
                    >
                      <Trash2 className="w-4 h-4" />
                    </button>
                  </div>
                </div>

                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2 bg-white/5 border border-white/10 px-3 py-1.5 rounded-[8px]">
                     {conn.status === 'Connected' && <CheckCircle2 className="w-3.5 h-3.5 text-[var(--color-semantic-positive)]" />}
                     {conn.status === 'Syncing' && <RefreshCw className="w-3.5 h-3.5 text-[var(--color-semantic-attention)] animate-spin" />}
                     {conn.status === 'Needs attention' && <AlertTriangle className="w-3.5 h-3.5 text-[var(--color-semantic-critical)]" />}
                     {conn.status === 'Warning' && <AlertTriangle className="w-3.5 h-3.5 text-[var(--color-semantic-attention)]" />}
                     {conn.status === 'Configured' && <Server className="w-3.5 h-3.5 text-white/50" />}
                     {conn.status === 'Disconnected' && <ShieldAlert className="w-3.5 h-3.5 text-rose-400" />}
                     <span className="text-[11px] font-extrabold text-white">{conn.status}</span>
                  </div>
                  <span className="text-[11px] font-bold text-white/50 flex items-center gap-1">
                    <Clock className="w-3 h-3" /> {isThisSyncing ? 'Syncing...' : conn.last_sync ? new Date(conn.last_sync).toLocaleString() : 'Not synced'}
                  </span>
                </div>
                
                <div className="mt-5 pt-4 border-t border-white/10 flex justify-between items-center">
                  <span className="text-[10px] text-white/70 font-mono">
                    Latency: <strong className="text-white">{conn.latency_ms == null ? 'Not measured' : `${conn.latency_ms}ms`}</strong>
                  </span>
                  
                  {conn.verification !== 'draft' && (
                    <button type="button" onClick={() => verifyConnection(conn.id)} className="text-xs text-blue-300">Verify connection</button>
                  )}
                  <span 
                    onClick={() => {
                      setDetailsModalData({
                        id: conn.id,
                        source: conn.name,
                        type: conn.type,
                        status: conn.status,
                        latency: conn.latency_ms,
                        timestamp: conn.checked_at || conn.verified_at || conn.last_sync || 'Not measured'
                      });
                    }}
                    className="text-xs font-bold text-blue-400 group-hover:underline cursor-pointer transition-colors"
                  >
                    View Details
                  </span>
                </div>
              </div>
            )
          })}
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        {/* Timeline */}
        <div className="bg-gradient-to-br from-[var(--color-surface-raised)] to-[var(--color-surface)] border border-white/10 rounded-[24px] p-8 shadow-[0_20px_50px_rgba(46,16,85,0.3)] text-white col-span-1">
           <h3 className="text-base font-bold text-white mb-6">Connection Activity</h3>
           <div className="space-y-6 relative before:absolute before:inset-0 before:ml-[11px] before:-translate-x-px md:before:mx-auto md:before:translate-x-0 before:h-full before:w-0.5 before:bg-gradient-to-b before:from-transparent before:via-white/20 before:to-transparent max-h-[400px] overflow-y-auto custom-scrollbar">
              {events.slice(0, 8).map((log, i) => {
                let logTypeColor = 'bg-[var(--color-accent)]'; // default blue
                if (log.source.toLowerCase().includes('kareo')) logTypeColor = 'bg-[var(--color-semantic-critical)]'; // red
                else if (log.source.toLowerCase().includes('practice fusion')) logTypeColor = 'bg-[var(--color-semantic-positive)]'; // green
                else if (log.source.toLowerCase().includes('gmail')) logTypeColor = 'bg-[var(--color-semantic-attention)]'; // orange

                return (
                  <div key={i} className="relative flex items-center justify-between md:justify-normal md:odd:flex-row-reverse group is-active">
                    <div className={`flex items-center justify-center w-6 h-6 rounded-full border-4 border-white ${logTypeColor} text-white shadow shrink-0 md:order-1 md:group-odd:-translate-x-1/2 md:group-even:translate-x-1/2 z-10 transition-transform ${pulse && i === 0 ? 'scale-125 ring-4 ring-blue-100' : ''}`}></div>
                    <div className="w-[calc(100%-4rem)] md:w-[calc(50%-2.5rem)] bg-white/5 p-3 rounded-[16px] border border-white/10 shadow-sm">
                      <div className="flex items-center justify-between mb-1">
                        <span className="font-bold text-white text-xs leading-tight">{log.type} from {log.source}</span>
                      </div>
                      <time className="text-[10px] font-bold text-white/50 uppercase">{new Date(log.timestamp).toLocaleTimeString([], {hour: '2-digit', minute:'2-digit'})}</time>
                    </div>
                  </div>
                );
              })}
           </div>
        </div>

      </div>

      {/* Add Integration Modal */}
      {isAddModalOpen && (
        <div className="fixed inset-0 z-[100] flex items-center justify-center bg-[#111827]/40 backdrop-blur-sm animate-in fade-in">
          <div className="bg-gradient-to-br from-[var(--color-surface-raised)] to-[var(--color-surface)] border border-white/10 rounded-[24px] w-full max-w-lg p-8 shadow-[0_20px_50px_rgba(46,16,85,0.3)] relative text-white animate-in zoom-in-95 duration-300 max-h-[90vh] overflow-y-auto">
            <button 
              onClick={() => {
                setIsAddModalOpen(false);
                setSelectedSystem(null);
              }} 
              className="absolute top-6 right-6 text-white/50 hover:text-white transition-colors"
            >
              <svg xmlns="http://www.w3.org/2000/svg" className="h-6 w-6" fill="none" viewBox="0 0 24 24" stroke="currentColor"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M6 18L18 6M6 6l12 12" /></svg>
            </button>
            
            {!selectedSystem ? (
              <>
                <h3 className="text-xl font-extrabold text-white mb-2 flex items-center gap-2">
                  <Plus className="w-5 h-5 text-[var(--color-accent)]" /> Connect New System
                </h3>
                <p className="text-sm font-medium text-white/70 mb-6">Select a system from the Sentinel Marketplace to integrate with your practice.</p>
                
                <div className="space-y-3 mb-6">
                   {[
                     { name: 'Practice Fusion', type: 'EHR System' },
                     { name: 'Standard FHIR R4 EHR', type: 'EHR System' },
                     { name: 'EHR system (other API)', type: 'EHR API' },
                     { name: 'CRM system', type: 'CRM' },
                     { name: 'Custom Developer Hook', type: 'Developer API' }
                   ].map(sys => (
                     <div 
                       key={sys.name} 
                       onClick={() => handleSelectSystem(sys.name)}
                       className="flex items-center justify-between p-4 border border-white/10 rounded-[16px] hover:border-[var(--color-accent)]/50 hover:bg-white/10 cursor-pointer transition-all group"
                     >
                        <div className="flex flex-wrap items-center gap-2 sm:gap-3 w-full md:w-auto">
                          <div className="w-10 h-10 bg-white/5 border border-white/10 rounded-full flex items-center justify-center group-hover:border-[var(--color-surface-raised)] bg-white/5 transition-all">
                            <Database className="w-4 h-4 text-white/70 group-hover:text-[var(--color-accent)]" />
                          </div>
                          <div>
                            <p className="text-sm font-bold text-white">{sys.name}</p>
                            <p className="text-[10px] text-white/50 font-bold uppercase">{sys.type}</p>
                          </div>
                        </div>
                        <button className="text-[11px] font-bold text-[var(--color-accent)] px-4 py-2 bg-transparent border border-white/20 rounded-[8px] group-hover:bg-emerald-500 group-hover:border-transparent group-hover:text-white transition-colors">
                          Connect
                        </button>
                     </div>
                   ))}
                </div>
              </>
            ) : (
              <form onSubmit={handleConnectSubmit} className="space-y-4">
                <h3 className="text-xl font-bold">Register {selectedSystem}</h3>
                <label className="block">Clinic
                  <select required value={clinicId} onChange={e => setClinicId(e.target.value)} className="block w-full bg-[#120524] p-2">
                    <option value="">Choose a clinic</option>
                    {clinics.map(c => <option key={c.id} value={c.id}>{c.name}</option>)}
                  </select>
                </label>
                <label className="block">Provider endpoint
                  <input type="url" required value={apiEndpoint} onChange={e => setApiEndpoint(e.target.value)} className="block w-full bg-[#120524] p-2" />
                </label>
                <label className="block">Client ID
                  <input required value={clientId} onChange={e => setClientId(e.target.value)} className="block w-full bg-[#120524] p-2" />
                </label>
                {connectError && <p role="alert">{connectError}</p>}
                <button type="submit" disabled={isSubmitting || !clinicId} className="rounded-xl bg-emerald-700 px-4 py-2">Register connection</button>
                <button type="button" onClick={() => setSelectedSystem(null)} className="px-4">Back to list</button>
              </form>
            )}
          </div>
        </div>
      )}

      {/* Details Modal */}
      {detailsModalData && (
        <div className="fixed inset-0 z-[100] flex items-center justify-center bg-[#111827]/40 backdrop-blur-sm animate-in fade-in">
          <div className="bg-gradient-to-br from-[var(--color-surface-raised)] to-[var(--color-surface)] border border-white/10 rounded-[24px] w-full max-w-2xl p-8 shadow-[0_20px_50px_rgba(46,16,85,0.3)] relative text-white animate-in zoom-in-95 duration-300">
            <button onClick={() => setDetailsModalData(null)} className="absolute top-6 right-6 text-white/50 hover:text-white transition-colors">
              <svg xmlns="http://www.w3.org/2000/svg" className="h-6 w-6" fill="none" viewBox="0 0 24 24" stroke="currentColor"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M6 18L18 6M6 6l12 12" /></svg>
            </button>
            <h3 className="text-xl font-extrabold text-white mb-2 flex items-center gap-2">
              <Activity className="w-5 h-5 text-blue-400" /> API Integration Logs
            </h3>
            <p className="text-sm font-medium text-white/70 mb-6">Live system status and communication channel configurations for {detailsModalData.source}.</p>
            
            <div className="bg-[#111827] rounded-[16px] p-6 overflow-hidden">
               <div className="flex items-center justify-between border-b border-[#374151] pb-3 mb-4">
                  <span className="text-[10px] font-mono text-[var(--color-semantic-positive)]">STATUS: ACTIVE (200 OK)</span>
                  <span className="text-[10px] font-mono text-white/50">{detailsModalData.timestamp}</span>
               </div>
               <pre className="text-xs font-mono text-[#A7F3D0] overflow-x-auto whitespace-pre-wrap">
{JSON.stringify({
  integrationId: detailsModalData.id,
  systemName: detailsModalData.source,
  subsystemType: detailsModalData.type,
  currentStatus: detailsModalData.status,
  pingLatencyMs: detailsModalData.latency,
  observedAt: detailsModalData.timestamp
}, null, 2)}
               </pre>
            </div>
            
            <div className="mt-6 flex justify-end">
              <button onClick={() => setDetailsModalData(null)} className="text-sm font-bold text-white bg-emerald-600 hover:bg-emerald-500 px-6 py-2.5 rounded-[16px] transition-colors">
                Close Log
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Custom modern Disconnect Confirmation Modal */}
      {disconnectingConnector && (
        <div className="fixed inset-0 z-[100] flex items-center justify-center bg-[#111827]/40 backdrop-blur-sm animate-in fade-in">
          <div className="bg-gradient-to-br from-[var(--color-surface-raised)] to-[var(--color-surface)] border border-white/10 rounded-[24px] w-full max-w-md p-8 shadow-[0_20px_50px_rgba(46,16,85,0.3)] relative text-white animate-in zoom-in-95 duration-300">
            <button 
              onClick={() => setDisconnectingConnector(null)} 
              className="absolute top-6 right-6 text-white/50 hover:text-white transition-colors"
            >
              <X className="w-5 h-5" />
            </button>
            
            <div className="flex flex-col items-center text-center space-y-4">
              <div className="w-12 h-12 bg-rose-500/10 border border-rose-500/30 rounded-full flex items-center justify-center text-rose-400">
                <ShieldAlert className="w-6 h-6" />
              </div>
              
              <div>
                <h3 className="text-lg font-extrabold text-white">Disconnect {disconnectingConnector.name}?</h3>
                <p className="text-xs text-white/70 mt-2 leading-relaxed">
                  Disconnecting this integration will immediately disable real-time telemetry events and webhook subscriptions. Diagnostic signals from this source will stop streaming to your feed.
                </p>
              </div>
              
              <div className="bg-white/5 border border-white/10 rounded-2xl p-3 w-full text-left">
                <p className="text-[10px] uppercase font-extrabold text-white/50 tracking-wider mb-1">Integration ID</p>
                <p className="text-xs font-mono font-bold text-white">{disconnectingConnector.id}</p>
              </div>

              <div className="flex gap-3 w-full pt-2">
                <button 
                  onClick={() => setDisconnectingConnector(null)}
                  className="flex-1 bg-white/10 border border-white/10 text-white/70 font-bold py-3 rounded-[16px] text-xs hover:bg-white/20 hover:text-white transition-colors"
                >
                  Keep Connection
                </button>
                <button 
                  onClick={() => handleDisconnect(disconnectingConnector.id)}
                  className="flex-1 bg-rose-600 hover:bg-rose-700 text-white font-bold py-3 rounded-[16px] text-xs transition-colors shadow-[0_4px_12px_rgba(220,38,38,0.2)]"
                >
                  Confirm Disconnect
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

    </div>
  );
};
