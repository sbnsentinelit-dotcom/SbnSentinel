import { useEffect, useState, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { Mail } from 'lucide-react';
import { fetchWithAuth } from '@/utils/fetchWithAuth';
import { ClinicConversation, type ChatMessage, type QuickThread } from './TeamMessagingView';

type Inbox = {unread_count: number; items: (ChatMessage & {sender_name: string})[]};
type Props = {clinic: string; me: number; open: boolean; toggle: () => void; close: () => void;
  canAnnounce: boolean; canMarkRead: boolean; canDirect: boolean; clinicSelector: ReactNode; openWorkspace?: () => void};

export function HeaderMail({clinic, me, open, toggle, close, canAnnounce, canDirect, canMarkRead, clinicSelector, openWorkspace}: Props) {
  const [inbox, setInbox] = useState<Inbox | null>(null);
  const [failed, setFailed] = useState(false);
  const [thread, setThread] = useState<QuickThread | null>(null);
  useEffect(() => {
    if (!clinic) return;
    let version = 0;
    let active = true;
    const refresh = async () => {
      const request = ++version;
      try {
        const res = await fetchWithAuth('/api/v1/pasme/chat/inbox?clinic_id=' + encodeURIComponent(clinic));
        if (!res.ok) throw new Error(String(res.status));
        const data: Inbox = await res.json();
        if (active && request === version) { setInbox(data); setFailed(false); }
      } catch {
        if (active && request === version) { setInbox(null); setFailed(true); setThread(null); }
      }
    };
    const onRead = (e: Event) => { if ((e as CustomEvent).detail?.clinic === clinic) void refresh(); };
    void refresh();
    const timer = window.setInterval(refresh, 15000);
    window.addEventListener('focus', refresh);
    window.addEventListener('clinic-chat-read', onRead);
    return () => { active = false; window.clearInterval(timer); window.removeEventListener('focus', refresh); window.removeEventListener('clinic-chat-read', onRead); };
  }, [clinic, open]);
  const count = inbox?.unread_count;
  return <div className="relative">
    <button type="button" aria-label="Open team messages" aria-expanded={open} onClick={toggle} className="relative hover:text-white transition-colors cursor-pointer">
      <Mail className="w-5 h-5 text-white/80 hover:text-white" />
      {count !== undefined && count > 0 && <span aria-label={count + ' unread'} className="absolute -top-1.5 -right-1.5 w-4 h-4 bg-[#2563EB] text-white text-[9px] font-bold rounded-full flex items-center justify-center border-2 border-[#120524]">{count > 99 ? '99+' : count}</span>}
    </button>
    {open && <div className="fixed right-3 mt-4 w-80 max-w-[calc(100vw-1.5rem)] sm:absolute sm:right-0 bg-[#120524] border border-white/10 rounded-[16px] premium-shadow z-50 animate-in fade-in slide-in-from-top-2">
      <div className="p-3 border-b border-white/10 flex justify-between items-center"><p className="text-sm font-bold text-white">Team Chat{count !== undefined && ' (' + count + ')'}</p>
        <button type="button" onClick={close} className="text-xs text-blue-400 font-bold hover:underline">Close</button></div>
      <div className="max-h-80 overflow-y-auto custom-scrollbar">
        {!clinic ? <div className="p-3">{clinicSelector}</div> : !inbox || !inbox.items.length ?
          <div className="p-6 text-center text-xs text-white/50">{failed ? 'Team inbox unavailable.' : !inbox ? 'Loading messages…' : 'No messages in team inbox.'}</div>
          : inbox.items.map(m => {
            const name = m.recipient_id === null ? 'Clinic announcements' : m.sender_name;
            return <button type="button" key={m.id} onClick={() => { setThread({peer: m.recipient_id === null ? 'clinic' : m.sender_id, name}); close(); }}
              className="w-full text-left p-3 border-b border-white/10 hover:bg-white/10 cursor-pointer flex gap-3 items-center">
              <span className="w-8 h-8 rounded-full bg-blue-500/20 border border-blue-500/30 flex items-center justify-center text-blue-400 font-bold text-xs flex-shrink-0">{name.charAt(0)}</span>
              <span className="flex-1 min-w-0"><strong className="block text-xs text-white truncate">{name}</strong><span className="block text-xs truncate mt-0.5 text-white/70">{m.text}</span></span>
              <span className="text-[9px] text-white/60">{new Date(m.created_at).toLocaleTimeString([], {hour:'2-digit', minute:'2-digit'})}</span>
            </button>;
          })}
      </div>
      {openWorkspace && <div className="p-2 border-t border-white/10 text-center"><button onClick={openWorkspace} className="text-xs font-bold text-blue-400 hover:underline">Open Clinical Workspace</button></div>}
    </div>}
    {thread && createPortal(<ClinicConversation key={String(thread.peer)} quick={thread} clinic={clinic} me={me} canDirect={canDirect} canMarkRead={canMarkRead} canAnnounce={canAnnounce} onClose={() => setThread(null)}/>, document.body)}
  </div>;
}
