import { authStorage } from '@/utils/authStorage';
import { fetchWithAuth } from '@/utils/fetchWithAuth';
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Search, MessageSquare, Send, CheckCircle2, X } from 'lucide-react';
import { getBackendWsBaseUrl } from '@/utils/wsUrl';
import { useVisibleChatReads } from '@/hooks/useVisibleChatReads';

type Room = { id: string; name: string };
type Contact = { id: number; name: string; role: string };
export type ChatMessage = { id: number; sender_id: number; recipient_id: number | null; created_at: string; text: string; unread?: boolean };
type Message = ChatMessage;
export type QuickThread = {peer: number | 'clinic'; name: string};

type MessagePage = { messages: Message[]; next_after: number; next_before: number | null; has_more: boolean;
  unread_threads?: {peer_id: number | null; count: number}[] };
function mergePage(previous: Message[], page: Message[]) {
  const rows = new Map(previous.map(row => [row.id, row]));
  for (const row of page) rows.set(row.id, row);
  return [...rows.values()].sort((a, b) => a.id - b.id);
}
async function readChat<T>(path: string): Promise<T> {
  const response = await fetchWithAuth('/api/v1/pasme/chat/' + path);
  if (!response.ok) throw new Error(String(response.status));
  return response.json();
}

export function TeamMessagingView({ canAnnounce, canMarkRead = false, canDirect = true }: { canAnnounce: boolean; canMarkRead?: boolean; canDirect?: boolean }) {
  const [rooms, setRooms] = useState<Room[]>([]);
  const [clinic, setClinic] = useState('');
  const [me, setMe] = useState<number | null>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    let active = true;
    Promise.all(['/api/v1/pasme/chat/rooms', '/api/v1/auth/me'].map(async path => {
      const response = await fetchWithAuth(path);
      if (!response.ok) throw new Error();
      return response.json();
    })).then(([available, actor]) => {
      if (!active) return;
      setRooms(available);
      setMe(actor.id);
      if (available.length === 1) setClinic(available[0].id);
    }).catch(() => { if (active) setError('Unable to load your clinic rooms.'); });
    return () => { active = false; };
  }, []);
  return <section className="space-y-4 text-white">
    <div>
      <h2 className="text-3xl font-extrabold flex items-center gap-3"><MessageSquare /> Team Messaging</h2>
      <p className="text-sm text-white/60 mt-1 font-medium">Secure, real-time clinical communication and operational alerts.</p>
    </div>
    <label className="flex items-center gap-3">Clinic
      <select value={clinic} onChange={e => setClinic(e.target.value)} className="bg-[var(--color-surface)] p-2 rounded">
        <option value="">Select clinic</option>
        {rooms.map(room => <option key={room.id} value={room.id}>{room.name}</option>)}
      </select>
    </label>
    {error && <p role="alert">{error}</p>}
    {clinic && me !== null && <ClinicConversation key={clinic} clinic={clinic} me={me} canAnnounce={canAnnounce} canDirect={canDirect} canMarkRead={canMarkRead} />}
  </section>;
}

export function ClinicConversation({ clinic, me, canAnnounce, canDirect, canMarkRead, quick, onClose }: {
  clinic: string; me: number; canAnnounce: boolean; canDirect: boolean; canMarkRead: boolean; quick?: QuickThread; onClose?: () => void;
}) {
  const [contacts, setContacts] = useState<Contact[]>([]);
  const [messages, setMessages] = useState<Message[]>([]);
  const [selected, setSelected] = useState<number | 'clinic' | null>(quick?.peer ?? null);
  const [search, setSearch] = useState('');
  const [draft, setDraft] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [older, setOlder] = useState(false);
  const pending = useRef<{ id: string; text: string; target: typeof selected } | null>(null);
  const [unread, setUnread] = useState(new Map<number | 'clinic', number>());
  const historyPanel = useRef<HTMLDivElement>(null);
  const sending = useRef(false);
  const generation = useRef(0);
  const forward = useRef<number | null>(null);
  const backward = useRef<number | null>(null);
  const refreshing = useRef(false);
  const refreshAgain = useRef(false);
  const loadingOlder = useRef(false);
  const url = '/api/v1/pasme/chat/';
  const scope = '?clinic_id=' + encodeURIComponent(clinic);
  const history = 'messages' + scope + '&paged=true' + (quick ?
    (quick.peer === 'clinic' ? '&announcements_only=true' : '&peer_id=' + quick.peer) : '');
  const resetAccess = useCallback(() => {
    generation.current++;
    forward.current = backward.current = null;
    refreshing.current = loadingOlder.current = refreshAgain.current = false;
    setMessages([]); setContacts([]); setOlder(false); setUnread(new Map());
    setSelected(null); setDraft(''); pending.current = null;
    setError('Clinic access ended.');
  }, []);
  const reload = useCallback(async () => {
    if (refreshing.current) { refreshAgain.current = true; return; }
    const version = generation.current;
    refreshing.current = true;
    try {
      const team = await readChat<Contact[]>('contacts' + scope);
      if (version !== generation.current) return;
      setContacts(team);
      do {
        refreshAgain.current = false;
        let more: boolean;
        do {
          const after: number | null = forward.current;
          const page = await readChat<MessagePage>(history + (after === null ? '' : '&after=' + after));
          if (version !== generation.current) return;
          if (after === null) {
            backward.current = page.next_before;
            setOlder(page.has_more);
          } else if (page.has_more && page.next_after <= after) {
            throw new Error('Invalid forward cursor');
          }
          forward.current = page.next_after;
          setUnread(new Map((page.unread_threads ?? []).map(t => [t.peer_id ?? 'clinic', t.count])));
          setMessages(previous => mergePage(previous, page.messages));
          more = after !== null && page.has_more;
        } while (more);
      } while (refreshAgain.current);
      setError('');
    } catch (err) {
      if (version !== generation.current) return;
      if ([401, 403, 404].includes(Number((err as {status?: number})?.status ?? (err as Error)?.message))) resetAccess();
      else setError('Unable to refresh this conversation.');
    } finally {
      if (version === generation.current) refreshing.current = false;
    }
  }, [history, scope, resetAccess]);
  useEffect(() => {
    let active = true;
    let socket: WebSocket | null = null;
    let retry: number | undefined;
    const base = getBackendWsBaseUrl();
    const connect = () => {
      const token = authStorage().getItem('token');
      if (!active || !base || !token) return;
      socket = new WebSocket(base + '/api/v1/pasme/chat/ws/' +
        encodeURIComponent('clinic_' + clinic) + '?token=' + encodeURIComponent(token));
      socket.onopen = socket.onmessage = () => { if (active) void reload(); };
      socket.onclose = event => {
        if (!active) return;
        if (event.code === 1008) { resetAccess(); return; }
        retry = window.setTimeout(connect, 1000);
      };
    };
    void reload();
    const onRead = (e: Event) => { if ((e as CustomEvent).detail?.clinic === clinic) void reload(); };
    window.addEventListener('clinic-chat-read', onRead);
    connect();
    const timer = window.setInterval(reload, 15000);
    return () => {
      active = false;
      window.removeEventListener('clinic-chat-read', onRead);
      generation.current++;
      refreshing.current = refreshAgain.current = loadingOlder.current = false;
      window.clearInterval(timer); window.clearTimeout(retry);
      if (socket) { socket.onclose = null; socket.close(); }
    };
  }, [clinic, reload, resetAccess]);
  const contact = contacts.find(item => item.id === selected);
  const audience = selected === 'clinic' ? 'Entire clinic' : contact?.name;
  const thread = messages.filter(row => selected === 'clinic' ? row.recipient_id === null :
    row.recipient_id !== null && ((row.sender_id === me && row.recipient_id === selected) ||
    (row.sender_id === selected && row.recipient_id === me)));
  const latestInThread = thread.at(-1)?.id;
  useVisibleChatReads(historyPanel, clinic, selected, messages, canMarkRead && !!(audience || quick));
  useEffect(() => {
    if (historyPanel.current) historyPanel.current.scrollTop = historyPanel.current.scrollHeight;
  }, [selected, latestInThread]);
  const previews = new Map<number, Message>();
  for (const row of messages) {
    if (row.recipient_id === null) continue;
    const other = row.sender_id === me ? row.recipient_id : row.sender_id;
    previews.set(other, row);
  }
  const selectable = selected === 'clinic' ? canAnnounce : canDirect && !!contact;
  const choose = (target: typeof selected) => { setSelected(target); setDraft(''); pending.current = null; };
  async function send() {
    if (!draft.trim() || !selectable || sending.current) return;
    sending.current = true;
    setBusy(true);
    const text = draft.trim();
    if (pending.current?.text !== text || pending.current.target !== selected) {
      pending.current = { id: crypto.randomUUID(), text, target: selected };
    }
    try {
      const path = selected === 'clinic' ? 'announcements' : 'direct/' + selected;
      const response = await fetchWithAuth(url + path + scope, {method: 'POST',
        headers: {'Content-Type': 'application/json'}, body: JSON.stringify({text, request_id: pending.current.id})});
      if (!response.ok) throw new Error();
      setDraft(''); pending.current = null;
      await reload();
    } catch { setError('Message could not be confirmed. Retry to check delivery.'); }
    finally { sending.current = false; setBusy(false); }
  }
  async function loadOlder() {
    if (backward.current === null || loadingOlder.current) return;
    const version = generation.current;
    loadingOlder.current = true;
    try {
      const page = await readChat<MessagePage>(history + '&before=' + backward.current);
      if (version !== generation.current) return;
      backward.current = page.next_before;
      setMessages(previous => mergePage(previous, page.messages));
      setOlder(page.has_more);
    } catch (err) {
      if (version !== generation.current) return;
      if ([401, 403, 404].includes(Number((err as {status?: number})?.status ?? (err as Error)?.message))) resetAccess();
      else setError('Unable to load older messages.');
    } finally {
      if (version === generation.current) loadingOlder.current = false;
    }
  }
  if (quick) return <div role="dialog" aria-label="Quick chat" aria-modal="true" className="fixed inset-0 z-[100] flex items-center justify-center bg-[#111827]/40 backdrop-blur-sm animate-in fade-in">
    <div className="bg-white/5 border border-white/10 rounded-[28px] w-full max-w-md premium-shadow overflow-hidden flex flex-col h-[500px] max-h-[90vh] animate-in zoom-in-95 duration-300">
      <div className="px-6 py-4 bg-[#F8FAFC] border-b border-[#E8EDF5] flex items-center justify-between">
        <div className="flex items-center gap-3"><span className="w-9 h-9 rounded-full bg-gradient-to-br from-[#2563EB] to-[#1D4ED8] flex items-center justify-center text-white font-extrabold text-sm">{quick.name.charAt(0)}</span>
          <div><h4 className="text-sm font-bold text-slate-900">{quick.name}</h4>{quick.peer !== 'clinic' && <small className="text-[10px] font-extrabold uppercase tracking-wider text-slate-500">Presence · Not in V1</small>}</div></div>
        <button type="button" aria-label="Close quick chat" onClick={onClose} className="w-8 h-8 rounded-full text-slate-500 hover:bg-slate-200/50 flex items-center justify-center"><X size={16}/></button>
      </div>
      <div ref={historyPanel} className="flex-1 p-6 overflow-y-auto space-y-4 bg-slate-50/50 custom-scrollbar">
        {error && <p role="alert">{error}</p>}
        {older && <button onClick={loadOlder}>Load older messages</button>}
        {thread.map(msg => <div key={msg.id} data-unread-id={msg.unread ? msg.id : undefined} className={'flex flex-col ' + (msg.sender_id === me ? 'items-end' : 'items-start')}>
          <small className="text-[9px] text-[#9CA3AF] font-bold mb-1 px-1">{msg.sender_id === me ? 'You' : contacts.find(c => c.id === msg.sender_id)?.name || 'Former clinic member'} · {new Date(msg.created_at).toLocaleTimeString()}</small>
          <p className={'px-4 py-2.5 rounded-[18px] max-w-[85%] text-xs font-semibold leading-relaxed shadow-sm whitespace-pre-wrap break-words ' + (msg.sender_id === me ? 'bg-[#2563EB] text-white rounded-tr-none' : 'bg-white/5 text-white border border-[#E8EDF5] rounded-tl-none')}>{msg.text}</p>
        </div>)}
      </div>
      {selectable && <form className="p-4 border-t border-[#E8EDF5] bg-white/5 flex gap-2 items-center" onSubmit={e => {e.preventDefault(); void send();}}>
        <input aria-label={'Message to ' + quick.name} className="min-w-0 flex-1 bg-slate-50 text-slate-900 placeholder:text-slate-500 border border-[#E8EDF5] rounded-2xl px-4 py-2 text-xs font-semibold outline-none focus:border-[#2563EB]" placeholder="Type your secure message..." value={draft} maxLength={2000} onChange={e => setDraft(e.target.value)}/>
        <button aria-label="Send quick message" className="bg-[#2563EB] hover:bg-blue-700 text-white font-bold text-xs px-4 py-2 rounded-2xl shadow-sm" disabled={busy || !draft.trim()}>Send</button>
      </form>}
    </div></div>;
  return <div className="grid gap-4 lg:grid-cols-[18rem_1fr] min-h-[28rem]">
    <aside className="p-4 space-y-2 rounded-2xl border border-white/10 bg-white/5">
      <label className="relative block"><Search size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-white/50"/><input aria-label="Search contacts" placeholder="Search staff or departments..." value={search} onChange={e => setSearch(e.target.value)}
        className="w-full bg-white/5 border border-white/10 rounded-[12px] pl-9 pr-4 py-2.5 text-sm text-white placeholder-white/40 focus:outline-none focus:border-blue-500/50" /></label>
      <button disabled={busy} onClick={() => choose('clinic')} className="block p-2 font-bold">Clinic announcements{unread.has('clinic') && <span aria-label={unread.get('clinic') + ' unread'}> ({unread.get('clinic')})</span>}</button>
      {contacts.filter(c => c.name.toLowerCase().includes(search.toLowerCase())).map(c => {
        const preview = previews.get(c.id);
        return <button disabled={busy} key={c.id} onClick={() => choose(c.id)} aria-pressed={selected === c.id}
          className={'w-full flex items-center gap-3 rounded-xl p-3 text-left ' + (selected === c.id ? 'bg-blue-600/20' : 'hover:bg-white/5')}>
          <span aria-hidden="true" className="w-10 h-10 rounded-full bg-white/10 grid place-items-center font-bold">{c.name.charAt(0)}</span>
          <span className="min-w-0 flex-1"><strong>{c.name}</strong><span className="block truncate text-xs opacity-70">
            {preview ? (preview.sender_id === me ? 'You: ' : 'Last message: ') + preview.text : c.role}
          </span></span>
          {unread.has(c.id) && <span aria-label={unread.get(c.id) + ' unread'} className="rounded-full bg-blue-600 px-2 text-xs">{unread.get(c.id)}</span>}
        </button>;
      })}
    </aside>
    <section className="rounded-2xl border border-white/10 bg-white/5 p-4 flex flex-col gap-3">
      {error && <p role="alert">{error}</p>}
      {audience ? <><h3 className="font-bold">{selected === 'clinic' ? 'Clinic announcements' : 'Direct message'} · {audience}</h3>
        {contact && <p className="text-xs opacity-70"><span aria-hidden="true">● </span>Presence · Not in V1</p>}
        {older && <button onClick={loadOlder}>Load older messages</button>}
        <div ref={historyPanel} className="flex-1 max-h-[55vh] overflow-y-auto space-y-3">
          {thread.length === 0 && !error && <p>No messages yet.</p>}
          {thread.map(row => <div key={row.id} data-unread-id={row.unread ? row.id : undefined} className={'max-w-[75%] rounded-2xl p-3 ' + (row.sender_id === me ? 'ml-auto bg-blue-600 text-right' : 'bg-white/5 border border-white/10')}>
            <span className="text-xs opacity-70">{row.sender_id === me ? 'You' : contacts.find(c => c.id === row.sender_id)?.name || 'Former clinic member'}</span>
            <p className="whitespace-pre-wrap break-words">{row.text}</p>
            <small>{new Date(row.created_at).toLocaleString()} {row.sender_id === me && <CheckCircle2 className="inline" size={12}/>}</small>
          </div>)}
        </div>
        {selectable && <form onSubmit={e => { e.preventDefault(); void send(); }} className="flex gap-2">
          <input aria-label={'Message to ' + audience} value={draft} onChange={e => setDraft(e.target.value)}
            placeholder={'Message to ' + audience} maxLength={2000} disabled={busy} className="flex-1 bg-white/5 p-3 rounded-xl"/>
          <button disabled={busy || !draft.trim()} className="bg-blue-600 rounded-xl p-3 flex items-center gap-2"><Send size={16}/>{selected === 'clinic' ? 'Send to entire clinic' : 'Send privately'}</button>
        </form>}
      </> : <p>Select a contact or clinic announcements.</p>}
    </section>
  </div>;
}
