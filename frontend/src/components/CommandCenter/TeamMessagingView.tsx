import { authStorage } from '@/utils/authStorage';
import { fetchWithAuth } from '@/utils/fetchWithAuth';
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Search, MessageSquare, Send, CheckCircle2 } from 'lucide-react';
import { getBackendWsBaseUrl } from '@/utils/wsUrl';

type Room = { id: string; name: string };
type Contact = { id: number; name: string; role: string };
type Message = { id: number; sender_id: number; recipient_id: number | null; created_at: string; text: string };

export function TeamMessagingView({ canAnnounce }: { canAnnounce: boolean }) {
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
    <h2 className="text-3xl font-extrabold flex items-center gap-3"><MessageSquare /> Team Messaging (PASME)</h2>
    <label className="flex items-center gap-3">Clinic
      <select value={clinic} onChange={e => setClinic(e.target.value)} className="bg-[var(--color-surface)] p-2 rounded">
        <option value="">Select clinic</option>
        {rooms.map(room => <option key={room.id} value={room.id}>{room.name}</option>)}
      </select>
    </label>
    {error && <p role="alert">{error}</p>}
    {clinic && me !== null && <ClinicConversation key={clinic} clinic={clinic} me={me} canAnnounce={canAnnounce} />}
  </section>;
}

function ClinicConversation({ clinic, me, canAnnounce }: { clinic: string; me: number; canAnnounce: boolean }) {
  const [contacts, setContacts] = useState<Contact[]>([]);
  const [messages, setMessages] = useState<Message[]>([]);
  const [selected, setSelected] = useState<number | 'clinic' | null>(null);
  const [search, setSearch] = useState('');
  const [draft, setDraft] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [older, setOlder] = useState(false);
  const pending = useRef<{ id: string; text: string; target: typeof selected } | null>(null);
  const [initialLatest, setInitialLatest] = useState<number | null>(null);
  const [lastSeen, setLastSeen] = useState<Record<number, number>>({});
  const historyPanel = useRef<HTMLDivElement>(null);
  const sending = useRef(false);
  const seq = useRef(0);
  const url = '/api/v1/pasme/chat/';
  const scope = '?clinic_id=' + encodeURIComponent(clinic);
  const reload = useCallback(async () => {
    const version = ++seq.current;
    try {
      const [team, history] = await Promise.all(['contacts', 'messages'].map(async path => {
        const response = await fetchWithAuth(url + path + scope);
        if (!response.ok) throw new Error();
        return response.json();
      }));
      if (version !== seq.current) return;
      setContacts(team);
      setInitialLatest(previous => previous ?? (history.at(-1)?.id ?? 0));
      setMessages(previous => {
        const rows = new Map(previous.map(row => [row.id, row]));
        for (const row of history as Message[]) rows.set(row.id, row);
        return [...rows.values()].sort((a, b) => a.id - b.id);
      });
      if (history.length === 100) setOlder(true);
      setError('');
    } catch {
      if (version === seq.current) {
        setContacts([]); setMessages([]); setError('Unable to load this conversation.');
      }
    }
  }, [scope]);
  useEffect(() => {
    void reload();
    const timer = window.setInterval(reload, 15000);
    const base = getBackendWsBaseUrl();
    const token = authStorage().getItem('token');
    const socket = base && token ? new WebSocket(base + '/api/v1/pasme/chat/ws/' +
      encodeURIComponent('clinic_' + clinic) + '?token=' + encodeURIComponent(token)) : null;
    if (socket) {
      socket.onmessage = () => { void reload(); };
      socket.onclose = e => { if (e.code === 1008) { ++seq.current; setMessages([]); setContacts([]); setError('Clinic access ended.'); } };
    }
    return () => { ++seq.current; window.clearInterval(timer); if (socket) { socket.onclose = null; socket.close(); } };
  }, [clinic, reload]);
  const contact = contacts.find(item => item.id === selected);
  const audience = selected === 'clinic' ? 'Entire clinic' : contact?.name;
  const thread = messages.filter(row => selected === 'clinic' ? row.recipient_id === null :
    row.recipient_id !== null && ((row.sender_id === me && row.recipient_id === selected) ||
    (row.sender_id === selected && row.recipient_id === me)));
  const latestInThread = thread.at(-1)?.id;
  useEffect(() => {
    if (typeof selected === 'number' && latestInThread !== undefined) {
      setLastSeen(previous => previous[selected] === latestInThread ? previous : { ...previous, [selected]: latestInThread });
    }
    if (historyPanel.current) historyPanel.current.scrollTop = historyPanel.current.scrollHeight;
  }, [selected, latestInThread]);
  const previews = new Map<number, Message>();
  const unread = new Map<number, number>();
  for (const row of messages) {
    if (row.recipient_id === null) continue;
    const other = row.sender_id === me ? row.recipient_id : row.sender_id;
    previews.set(other, row);
    if (initialLatest !== null && selected !== other && row.sender_id === other &&
        row.id > (lastSeen[other] ?? initialLatest)) {
      unread.set(other, (unread.get(other) ?? 0) + 1);
    }
  }
  const selectable = selected === 'clinic' ? canAnnounce : !!contact;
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
    if (!messages.length) return;
    try {
      const response = await fetchWithAuth(url + 'messages' + scope + '&before=' + messages[0].id);
      if (!response.ok) throw new Error();
      const rows: Message[] = await response.json();
      setMessages(previous => [...rows.filter(row => !previous.some(item => item.id === row.id)), ...previous]);
      setOlder(rows.length === 100);
    } catch { setError('Unable to load older messages.'); }
  }
  return <div className="grid gap-4 lg:grid-cols-[18rem_1fr] min-h-[28rem]">
    <aside className="p-4 space-y-2 rounded-2xl border border-white/10 bg-white/5">
      <label className="flex items-center gap-2"><Search size={16}/><input aria-label="Search contacts" placeholder="Search contacts" value={search} onChange={e => setSearch(e.target.value)} /></label>
      <button disabled={busy} onClick={() => choose('clinic')} className="block p-2 font-bold">Clinic announcements</button>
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
        {contact && <p className="text-xs opacity-70"><span aria-hidden="true">● </span>Presence unavailable</p>}
        {older && <button onClick={loadOlder}>Load older messages</button>}
        <div ref={historyPanel} className="flex-1 max-h-[55vh] overflow-y-auto space-y-3">
          {thread.length === 0 && !error && <p>No messages yet.</p>}
          {thread.map(row => <div key={row.id} className={'max-w-[75%] rounded-2xl p-3 ' + (row.sender_id === me ? 'ml-auto bg-blue-600 text-right' : 'bg-white/5 border border-white/10')}>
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
