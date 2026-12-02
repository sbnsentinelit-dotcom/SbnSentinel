'use client';

import React, { FormEvent, useEffect, useRef, useState } from 'react';
import { Building, Plus, X } from 'lucide-react';
import { ApiError, fetchWithAuth } from '@/utils/fetchWithAuth';

const api = '/api/v1/clinics';
const days = ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun'];
const statuses = ['Draft', 'Active', 'Inactive', 'Suspended'];
const input = 'w-full bg-[var(--color-surface)] border border-white/10 rounded-[12px] py-2.5 px-4 text-sm text-white outline-none focus:border-blue-500';
const panel = 'bg-white/5 border border-white/10 rounded-[24px]';
const action = 'text-[11px] font-bold bg-white/10 text-white/80 hover:text-white px-3 py-1.5 rounded-lg';
const primary = 'bg-[#2563EB] hover:bg-[#1D4ED8] text-white px-5 py-2.5 rounded-[12px] text-sm font-bold';
const names = {name:'Clinic Name', code:'Clinic code', email:'Contact email', phone:'International phone', address:'Address',
  city:'City', state:'State / region', zip_code:'ZIP / postal code', country:'Country', time_zone:'Time zone', org_id:'Organization', status:'Status'};
type Profile = Record<keyof typeof names, string>;
type Hours = Record<string, {start: string; end: string} | null>;
type Policy = {hours: Hours | null; delay_threshold_minutes: number; consult_slot_minutes: number; cleaning_minutes: number};
type Channels = {notify_email: boolean; notify_sms: boolean; notify_desktop: boolean; preferred_connector_types: string[]};
type Clinic = Profile & {id: string; organization?: string; created_at?: string; version: number; settings?: Policy;
  channels?: Channels; administrators?: {id:number; name:string}[]};
type Options = {parents: {id:string; name:string; country:string; time_zone:string}[]; countries:Record<string,string[]>; can_suspend:boolean; operational_defaults:Policy; connector_types:string[]};
type Member = {id:string; name:string; status:string; org_id:string; clinic_id?:string; role:string};
const empty = Object.fromEntries(Object.keys(names).map(key => [key, ''])) as Profile;
const policyLabels = {delay_threshold_minutes:'Delay threshold (minutes)', consult_slot_minutes:'Consultation slot (minutes)', cleaning_minutes:'Room cleaning (minutes)'};
const daysLabel = new Intl.DateTimeFormat('en', {weekday:'long', timeZone:'UTC'});
function reason(error: unknown) {
  if (error instanceof ApiError && Array.isArray(error.data?.detail)) {
    return error.data.detail.map((i:{loc:string[];msg:string}) => [i.loc.slice(1).join('.'), i.msg].filter(Boolean).join(' · ')).join('; ');
  }
  return error instanceof Error ? error.message : 'Request failed. Please retry.';
}
async function read<T>(url: string, opts?: RequestInit): Promise<T> {
  const response = await fetchWithAuth(url, opts);
  return response.json();
}

export function ClinicDirectory({canCreate, canEdit, canStatus, canAssign, organizationId}: {
  canCreate:boolean; canEdit:boolean; canStatus:boolean; canAssign:boolean; organizationId?:string;
}) {
  const [rows,setRows] = useState<Clinic[]>([]);
  const [search,setSearch] = useState(''), [city,setCity] = useState(''), [status,setStatus] = useState(''), [sort,setSort] = useState('name');
  const [page,setPage] = useState(0), [total,setTotal] = useState(0), [reload,setReload] = useState(0);
  const [loading,setLoading] = useState(true), [error,setError] = useState(''), [feedback,setFeedback] = useState('');
  const [options,setOptions] = useState<Options | null>(null);
  const [mode,setMode] = useState<'add'|'edit'|'view'|null>(null), [detail,setDetail] = useState<Clinic|null>(null);
  const [form,setForm] = useState<Profile>(empty), [policy,setPolicy] = useState<Policy|null>(null), [channels,setChannels] = useState<Channels|null>(null);
  const [members,setMembers] = useState<Member[]>([]), [member,setMember] = useState('');
  const [postalVerified,setPostalVerified] = useState(false);
  const [formError,setFormError] = useState(''), [busy,setBusy] = useState(false);
  const mutation = useRef(false), generation = useRef(0);
  const [detailLoading,setDetailLoading] = useState(false);
  const pageSize = 25;
  useEffect(() => {
    let current = true;
    const params = new URLSearchParams({limit:String(pageSize),offset:String(page*pageSize),sort});
    if (search.trim()) params.set('search',search.trim());
    if (city.trim()) params.set('city',city.trim());
    if (status) params.set('status',status);
    setLoading(true); setError('');
    fetchWithAuth(api + '/?' + params).then(async res => {
      const list: Clinic[] = await res.json();
      if (current) {
        setRows(list); setTotal(Number(res.headers?.get('X-Total-Count') ?? list.length));
      }
    }).catch(e => {if (current) {setRows([]); setError(reason(e));}}).finally(() => {if (current) setLoading(false);});
    return () => {current = false;};
  }, [search,city,status,sort,page,reload]);
  useEffect(() => {
    let current=true;
    if (canStatus) read<Options>(api+'/registration-options').then(value=>{if(current)setOptions(value);}).catch(()=>{});
    return () => {current=false;};
  },[canStatus]);
  useEffect(() => () => { generation.current++; }, []);
  function close() {generation.current++; setMode(null); setFormError('');}
  async function open(next: 'add'|'edit'|'view', id?:string) {
    const turn = ++generation.current;
    setMode(next); setPostalVerified(false); setDetail(null); setForm(empty); setPolicy(null); setChannels(null); setMembers([]); setMember('');
    setFormError(''); setFeedback(''); setDetailLoading(true);
    try {
      const [opts, row] = await Promise.all([
        canEdit || canCreate ? read<Options>(api+'/registration-options') : Promise.resolve(null),
        id ? read<Clinic>(api+'/'+encodeURIComponent(id)) : Promise.resolve(null)
      ]);
      if (generation.current !== turn) return;
      setOptions(opts);
      const parent = opts?.parents?.find(p => p.id === organizationId) || (opts?.parents?.length === 1 ? opts.parents[0] : undefined);
      setForm(row ? Object.fromEntries(Object.keys(names).map(k => [k,row[k as keyof Profile] ?? ''])) as Profile :
        {...empty,org_id:parent?.id || '',country:parent?.country || '',time_zone:parent?.time_zone || '',status:'Draft'});
      setDetail(row); setPolicy(row?.settings || opts?.operational_defaults || null); setChannels(row?.channels || null);
      if (row && canAssign && row.status === 'Active' && next === 'view') {
        const team = await read<Member[]>('/api/v1/settings/team?org_id='+encodeURIComponent(row.org_id));
        if (generation.current === turn) setMembers(team.filter(u => u.status === 'Active' && u.org_id === row.org_id &&
          (!u.clinic_id || u.clinic_id === row.id) && ['Staff User','Practice Manager','Operations Manager','Unassigned'].includes(u.role)));
      }
    } catch(e) {if (generation.current === turn) setFormError(reason(e));}
    finally {if (generation.current === turn) setDetailLoading(false);}
  }
  async function change(work:()=>Promise<void>, modal:boolean) {
    if (mutation.current) return;
    mutation.current = true; setBusy(true); setFeedback(''); setFormError('');
    try {await work(); setReload(n=>n+1);}
    catch(e) {if(modal) setFormError(reason(e)); else setFeedback(reason(e));}
    finally {mutation.current=false;setBusy(false);}
  }
  function save(e:FormEvent) {
    e.preventDefault();
    void change(async () => {
      const body:Record<string,unknown> = {...form};
      if (detail) {
        delete body.code; delete body.org_id; delete body.status;
        body.expected_version = detail.version;
        if (channels) body.channels=channels;
      }
      if (!detail || form.country !== detail.country || form.zip_code !== detail.zip_code) body.postal_code_verified = postalVerified;
      if (policy) body.settings=policy;
      await read(api+'/'+(detail ? encodeURIComponent(detail.id) : ''),{method:detail?'PATCH':'POST',
        headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
      close(); setFeedback(detail?'Clinic updated.':'Clinic created.');
    },true);
  }
  function transition(row:Clinic,next:string) {
    void change(async()=>{
      await read(api+'/'+encodeURIComponent(row.id)+'/status',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({status:next})});
      setFeedback(row.name+' is now '+next+'.');
    },false);
  }
  function setField(key:keyof Profile,value:string) {
    if (key === "zip_code" || key === "country" || key === "org_id") setPostalVerified(false);
    setForm(prev => {
      if (key === 'org_id') {const p=options?.parents.find(o=>o.id===value);return {...prev,org_id:value,country:p?.country||'',time_zone:p?.time_zone||''};}
      if (key === 'country') return {...prev,country:value,time_zone:options?.countries[value]?.length===1?options.countries[value][0]:''};
      return {...prev,[key]:value};
    });
  }
  function field(key:keyof Profile, choices?: {value:string; label:string}[], locked=false) {
    return <label key={key} className="block text-sm font-bold text-white/70">{names[key]}
      {choices ? <select aria-label={names[key]} className={input} value={form[key]} disabled={locked} required onChange={e=>setField(key,e.target.value)}>
        <option value="">Select {names[key].toLowerCase()}</option>{choices.map(c=><option key={c.value} value={c.value}>{c.label}</option>)}
      </select> : <input className={input} value={form[key]} required readOnly={locked} type={key==='email'?'email':key==='phone'?'tel':'text'} onChange={e=>setField(key,e.target.value)} />}
    </label>;
  }
  const choices=(values:string[])=>values.map(value=>({value,label:value}));
  const countryName = new Intl.DisplayNames(['en'],{type:'region'});
  return <div className="space-y-6 animate-in fade-in duration-300">
    <div className={'flex justify-between items-center p-6 '+panel}><div><h3 className="text-xl font-bold text-white mb-1">Clinic locations</h3>
      <p className="text-sm text-white/50">Manage your organization's physical clinic locations.</p></div>
      {canCreate && <button className={primary+' flex items-center gap-2'} onClick={()=>void open('add')}><Plus size={16}/> Add Clinic</button>}</div>
    <div className="flex flex-wrap items-end gap-3 text-sm">
      <label>Search<input className={input} placeholder="Clinic name or code" value={search} onChange={e=>{setPage(0);setSearch(e.target.value);}}/></label>
      <label>City<input className={input} value={city} onChange={e=>{setPage(0);setCity(e.target.value);}}/></label>
      <label>Status<select className={input} value={status} onChange={e=>{setPage(0);setStatus(e.target.value);}}><option value="">All statuses</option>{statuses.map(s=><option key={s}>{s}</option>)}</select></label>
      <label>Sort by<select className={input} value={sort} onChange={e=>{setPage(0);setSort(e.target.value);}}>{[['name','Name A–Z'],['-name','Name Z–A'],['code','Code'],['city','City'],['-created','Newest']].map(([v,l])=><option key={v} value={v}>{l}</option>)}</select></label>
    </div>
    {feedback && <p role="status">{feedback}</p>}
    <div className={panel+' overflow-x-auto'}><table className="w-full text-left border-collapse"><thead><tr className="border-b border-white/10 bg-white/[0.02]">
      {['Clinic Name','Organization','Address','Phone','City','State','Status','Created','Actions'].map(h=><th key={h} className="py-4 px-4 text-[10px] font-extrabold text-white/60 uppercase tracking-wider">{h}</th>)}</tr></thead>
      <tbody>{loading || error || !rows.length ? <tr><td colSpan={9} className="py-8 text-center text-sm text-white/60">{loading?'Loading clinics…':error?<>{error} <button className={action} onClick={()=>setReload(n=>n+1)}>Retry</button></>:search||city||status?'No matching clinics.':'No clinics configured.'}</td></tr>:
        rows.map(row=><tr key={row.id} className="border-b border-white/10 hover:bg-white/[0.02]">
          <td className="py-4 px-4"><div className="flex gap-3 items-center"><Building size={16}/><div><strong>{row.name}</strong><div className="text-xs text-white/60">{row.code} · ID: {row.id}</div></div></div></td>
          {[row.organization||row.org_id,row.address,row.phone,row.city,row.state].map((v,i)=><td key={i} className="py-4 px-4 text-sm text-white/70">{v||'—'}</td>)}
          <td><span className={'px-3 py-1 rounded-full text-xs '+(row.status==='Active'?'bg-emerald-500/10 text-emerald-400':'bg-white/10 text-white/60')}>{row.status}</span></td>
          <td className="px-4 text-sm">{row.created_at?.slice(0,10)||'—'}</td><td className="p-3"><div className="flex gap-1">
            <button className={action} onClick={()=>void open('view',row.id)}>View</button>
            {canEdit&&<button className={action} onClick={()=>void open('edit',row.id)}>Edit</button>}
            {canStatus&&row.status!=='Suspended'&&<button className={action} disabled={busy} onClick={()=>transition(row,row.status==='Active'?'Inactive':'Active')}>{row.status==='Active'?'Deactivate':'Activate'}</button>}
            {canStatus&&options?.can_suspend&&['Active','Inactive','Suspended'].includes(row.status)&&<button className={action} disabled={busy} onClick={()=>transition(row,row.status==='Suspended'?'Inactive':'Suspended')}>{row.status==='Suspended'?'Release suspension':'Suspend'}</button>}
          </div></td></tr>)}</tbody></table></div>
    {(page>0||total>pageSize)&&<div className="flex gap-3"><button disabled={!page} onClick={()=>setPage(p=>p-1)}>Previous</button><span>{page*pageSize+1}–{Math.min((page+1)*pageSize,total)} of {total}</span><button disabled={(page+1)*pageSize>=total} onClick={()=>setPage(p=>p+1)}>Next</button></div>}
    {mode && <div role="dialog" aria-modal="true" aria-labelledby="clinic-dialog-title" className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm p-4">
      <div className="relative w-full max-w-2xl max-h-[90vh] overflow-y-auto bg-[var(--color-surface)] border border-white/10 rounded-[24px] shadow-2xl p-6 text-white">
        <button className="absolute top-4 right-4" aria-label="Close" disabled={busy} onClick={close}><X size={20}/></button>
        <h3 id="clinic-dialog-title" className="text-xl font-bold mb-4">{mode==='add'?'Add New Clinic':mode==='edit'?'Edit Clinic':'Clinic details'}</h3>
        {formError&&<p role="alert" className="text-rose-300 mb-3">{formError}</p>}
        {detailLoading ? <p>Loading clinic information…</p> : mode==='view'&&detail ? <div className="space-y-4">
          <section><h4>General information</h4><p>{detail.name} · {detail.code} · {detail.status}</p><p>{detail.organization||detail.org_id}</p></section>
          <section><h4>Contact information</h4><p>{[detail.email,detail.phone].filter(Boolean).join(' · ')}</p><p>{[detail.address,detail.city,detail.state,detail.zip_code,detail.country].filter(Boolean).join(', ')}</p></section>
          {detail.settings&&<><section><h4>Operating hours</h4>{detail.settings.hours?days.map(d=><div key={d}>{d.toUpperCase()} · {detail.settings!.hours![d]?Object.values(detail.settings!.hours![d]!).join(' – '):'Closed'}</div>):<p>Hours not configured</p>}</section>
            <section><h4>Settings</h4><p>{detail.time_zone}</p>{Object.entries(policyLabels).map(([k,v])=><div key={k}>{v} · {detail.settings![k as keyof typeof policyLabels]}</div>)}
              {channels&&<p>Notifications · {[channels.notify_desktop&&'In-app',channels.notify_email&&'Email',channels.notify_sms&&'SMS'].filter(Boolean).join(', ')||'Off'}<br/>Preferred connectors · {channels.preferred_connector_types.join(', ')||'None'}</p>}</section>
            <section><h4>Assigned administrators</h4><p>{detail.administrators?.map(u=>u.name).join(', ')||'No administrators assigned.'}</p>
            {canAssign&&detail.status==='Active'&&<div className="flex gap-2"><select aria-label="Eligible administrator" className={input} value={member} onChange={e=>setMember(e.target.value)}><option value="">Select a member</option>{members.map(u=><option key={u.id} value={u.id}>{u.name}</option>)}</select>
              <button disabled={busy||!member} className={action} onClick={()=>void change(async()=>{await read(api+'/'+detail.id+'/administrators/'+member,{method:'PUT'});await open('view',detail.id);},true)}>Assign</button></div>}</section></>}
        </div> : (mode==='add'||detail)&&options ? <form onSubmit={save} className="space-y-4">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          {field('name')}{field('code',undefined,!!detail)}
          {field('org_id',(options.parents||[]).map(p=>({value:p.id,label:p.name})),!!detail||options.parents?.length===1)}
          {field('status',choices(detail?[form.status]:['Draft','Active']),!!detail)}
          {(['email','phone','address','city','state','zip_code'] as const).map(k=>field(k))}
          {field('country',Object.keys(options.countries||{}).map(value=>({value,label:countryName.of(value)||value})))}
          {field('time_zone',choices(options.countries?.[form.country]||[]))}</div>
          {(!detail || form.zip_code!==detail.zip_code || form.country!==detail.country) && <label className="block"><input type="checkbox" required checked={postalVerified} onChange={e=>setPostalVerified(e.target.checked)}/> I verified the postal code against the clinic address.</label>}
          {policy&&<fieldset className="space-y-2"><legend>Operational settings</legend>{(Object.keys(policyLabels) as (keyof typeof policyLabels)[]).map(k=><label key={k} className="block">{policyLabels[k]}<input className={input} type="number" required min={1} value={policy[k]} onChange={e=>setPolicy({...policy,[k]:Number(e.target.value)})}/></label>)}</fieldset>}
          {policy&&<fieldset><legend>Operating hours</legend><label><input type="checkbox" checked={!!policy.hours} onChange={e=>setPolicy({...policy,hours:e.target.checked?Object.fromEntries(days.map(d=>[d,null])):null})}/> Configure weekly schedule</label>
            {policy.hours&&days.map((d,i)=>{const h=policy.hours![d];const set=(v:typeof h)=>setPolicy({...policy,hours:{...policy.hours,[d]:v}});
              return <div key={d} className="flex gap-2 items-center py-1"><label><input type="checkbox" checked={!!h} onChange={e=>set(e.target.checked?{start:'',end:''}:null)}/> {daysLabel.format(new Date(Date.UTC(2024,0,1+i)))}</label>
                {h?<>{(['start','end'] as const).map(k=><input key={k} aria-label={d+' '+k} required type="time" className={input} value={h[k]} onChange={e=>set({...h,[k]:e.target.value})}/>)}</>:<span>Closed</span>}</div>;})}</fieldset>}
          {channels&&<fieldset><legend>Notifications and preferred connectors</legend>{(['notify_desktop','notify_email','notify_sms'] as const).map((k,i)=><label key={k} className="mr-4"><input type="checkbox" checked={channels[k]} onChange={e=>setChannels({...channels,[k]:e.target.checked})}/> {['In-app','Email','SMS'][i]}</label>)}
            <div>{options.connector_types?.map(c=><label key={c} className="mr-3"><input type="checkbox" checked={channels.preferred_connector_types.includes(c)} onChange={e=>setChannels({...channels,preferred_connector_types:e.target.checked?[...channels.preferred_connector_types,c]:channels.preferred_connector_types.filter(v=>v!==c)})}/> {c}</label>)}</div></fieldset>}
          <div className="flex justify-end gap-3"><button type="button" className={action} disabled={busy} onClick={close}>Cancel</button><button className={primary} disabled={busy}>{detail?'Save Clinic':'Create Clinic'}</button></div>
        </form>:<button className={action} onClick={close}>Close</button>}
      </div></div>}
  </div>;
}
