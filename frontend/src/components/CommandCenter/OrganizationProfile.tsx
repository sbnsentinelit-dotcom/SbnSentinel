'use client';

import { useEffect, useState, type FormEvent } from 'react';
import { X } from 'lucide-react';
import { ApiError, fetchWithAuth } from '@/utils/fetchWithAuth';
import { Button } from '@/components/UI/Button';

const fields = {
  name: 'Organization name', legal_name: 'Legal name', display_name: 'Display name',
  organization_code: 'Organization code', contact_person: 'Contact person', contact_email: 'Contact email',
  contact_phone: 'International phone', address: 'Address', country: 'Country', time_zone: 'Time zone', status: 'Status',
};
type Field = keyof typeof fields;
type Values = Record<Field, string>;
type Preferences = {
  language: string; date_format: string; time_format: string; notify_email: boolean; notify_sms: boolean;
  notify_desktop: boolean; notify_copay: boolean; preferred_connector_types: string[];
};
type Details = Values & {
  preferences?: Preferences; can_edit_preferences?: boolean;
  id: string; clinics: number; active_clinics: number; users: number;
  administrators?: {id: number; name: string; email: string; active: boolean}[];
};
const empty: Values = { name: '', legal_name: '', display_name: '', organization_code: '', contact_person: '',
  contact_email: '', contact_phone: '', address: '', country: '', time_zone: '', status: '' };
const inputStyle = 'w-full min-w-0 border border-white/10 rounded-2xl px-4 py-3 text-sm text-white bg-white/5 focus:outline-none focus:border-white/40 disabled:opacity-60';
const optionStyle = 'bg-[var(--color-surface)] text-white';
const countries: Record<string, string> = { AE: 'United Arab Emirates', GB: 'United Kingdom', US: 'United States' };

function PreferenceForm({ id, saved, types, editable, zone }: {
  id: string; saved: Preferences; types: string[]; editable: boolean; zone: string;
}) {
  const [value, setValue] = useState(saved);
  const [previous, setPrevious] = useState(saved);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const [failure, setFailure] = useState('');
  async function save(e: FormEvent) {
    e.preventDefault();
    if (busy || !editable) return;
    setBusy(true); setMessage(''); setFailure('');
    try {
      const res = await fetchWithAuth('/api/v1/organizations/' + encodeURIComponent(id) + '/preferences', {
        method: 'PUT', headers: {'Content-Type':'application/json'}, body: JSON.stringify({ ...value, previous }),
      });
      const stored = await res.json();
      setPrevious(stored); setValue(stored); setMessage('Organization preferences saved.');
    } catch (err) { setFailure(err instanceof Error ? err.message : 'Preferences could not be saved.'); }
    finally { setBusy(false); }
  }
  return <form onSubmit={save} className="space-y-4 border-t border-white/10 pt-4">
    <h4 className="font-bold">Organization preferences</h4>
    <p className="text-sm text-white/70">Default time zone · {zone}</p>
    <fieldset disabled={!editable || busy} className="space-y-4"><div className="grid gap-3 sm:grid-cols-3">
    {(['language','date_format','time_format'] as const).map(field => <label key={field} className="text-sm">
      {{language:'Default language',date_format:'Date format',time_format:'Time format'}[field]}
      <select className={inputStyle} value={value[field]} onChange={e => setValue({...value,[field]:e.target.value})}>
        {field === 'language' && value.language !== 'en' && <option className={optionStyle} disabled value={value.language ?? ''}>Select a supported language</option>}
        {({language:['en'],date_format:['YYYY-MM-DD','DD/MM/YYYY','MM/DD/YYYY'],time_format:['12h','24h']}[field]).map(v =>
          <option key={v} value={v} className={optionStyle}>{v === 'en' ? 'English' : v}</option>)}
      </select></label>)}</div>
    <fieldset><legend className="text-sm font-bold mb-2">Default notifications</legend><div className="flex flex-wrap gap-4">
      {(['notify_email','notify_sms','notify_desktop','notify_copay'] as const).map(key =>
        <label key={key} className="text-sm"><input type="checkbox" checked={value[key]}
          onChange={e => setValue({...value,[key]:e.target.checked})} /> {{notify_email:'Email',notify_sms:'SMS',notify_desktop:'Desktop',notify_copay:'Copay'}[key]}</label>)}
    </div></fieldset>
    <fieldset><legend className="text-sm font-bold mb-2">Preferred connector types</legend><div className="flex flex-wrap gap-4">
      {types.map(t => <label key={t} className="text-sm"><input type="checkbox" checked={value.preferred_connector_types.includes(t)}
        onChange={e => setValue({...value,preferred_connector_types:e.target.checked ? [...value.preferred_connector_types,t] : value.preferred_connector_types.filter(v => v !== t)})} /> {t}</label>)}
    </div></fieldset></fieldset>
    {editable && <Button type="submit" disabled={busy} variant="secondary">Save preferences</Button>}
    {message && <p role="status">{message}</p>}{failure && <p role="alert" className="text-rose-300">{failure}</p>}
  </form>;
}

interface Props {
  id?: string; platform?: boolean; onSaved?: () => void; onClose?: () => void;
}

export function OrganizationProfile({ id, platform = false, onSaved, onClose }: Props) {
  const [data, setData] = useState<Details | null>(null);
  const [form, setForm] = useState<Values>(empty);
  const [zones, setZones] = useState<Record<string, string[]>>({});
  const [connectorTypes, setConnectorTypes] = useState<string[]>([]);
  const [ready, setReady] = useState(false);
  const [retry, setRetry] = useState(0);
  const [busy, setBusy] = useState(false);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState('');
  const [inviteEmail, setInviteEmail] = useState('');
  const root = '/api/v1/organizations';
  const route = id ? root + '/' + encodeURIComponent(id) : root;
  useEffect(() => {
    let active = true;
    setReady(false);
    setErrors({});
    Promise.all([
      fetchWithAuth(root + '/registration-options').then(r => r.json()),
      id ? fetchWithAuth(route).then(r => r.json()) : Promise.resolve(null),
    ]).then(([options, record]) => {
      if (!active) return;
      setZones(options.countries);
      setConnectorTypes(options.connector_types || []);
      setData(record);
      setForm(Object.fromEntries(Object.keys(empty).map(k => [k, record?.[k] ?? ''])) as Values);
      setReady(true);
    }).catch(error => { if (active) setErrors({ form: error.message || 'Organization could not be loaded.' }); });
    return () => { active = false; };
  }, [id, route, retry]);

  function change(key: Field, value: string) {
    setForm(old => ({ ...old, [key]: value, ...(key === 'country' ? { time_zone: '' } : {}) }));
    setErrors(old => ({ ...old, [key]: '', form: '' }));
    setMessage('');
  }
  async function save(event: FormEvent) {
    event.preventDefault();
    if (!ready || busy) return;
    setBusy(true); setErrors({}); setMessage('');
    const payload = Object.fromEntries((Object.keys(fields) as Field[]).filter(key => !id ||
      (key !== 'status' && form[key] !== (data?.[key] ?? '') && (platform || !['country','legal_name','organization_code'].includes(key))))
      .map(key => [key, form[key]]));
    try {
      const res = await fetchWithAuth(route, { method: id ? 'PATCH' : 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) });
      const saved = await res.json();
      setData(old => ({ ...old, ...saved }));
      if (payload.contact_phone && saved.contact_phone) {
        setForm(old => old.contact_phone === payload.contact_phone ? { ...old, contact_phone: saved.contact_phone } : old);
      }
      setMessage(id ? 'Organization saved.' : 'Organization created.');
      onSaved?.();
      if (!id) onClose?.();
    } catch (error) {
      const details = error instanceof ApiError && error.data?.detail;
      const issues = Array.isArray(details) ? Object.fromEntries(details.map(issue => [issue.loc.at(-1), issue.msg])) : {};
      setErrors(Object.keys(issues).length ? issues : { form: error instanceof Error ? error.message : 'Organization could not be saved.' });
    } finally { setBusy(false); }
  }
  async function invite(event: FormEvent) {
    event.preventDefault();
    if (busy || !id) return;
    setBusy(true); setMessage(''); setErrors({});
    try {
      const response = await fetchWithAuth('/api/v1/super-admin/users/invite', { method: 'POST',
        headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ org_id: id, email: inviteEmail, role: 'Organization Administrator' }) });
      const invited = await response.json();
      setInviteEmail(''); setRetry(i => i + 1);
      setMessage(invited.email_sent ? 'Administrator invitation sent.' : 'Invitation saved. Email delivery needs attention.');
    } catch (e) { setErrors({ form: e instanceof Error ? e.message : 'Invitation failed.' }); }
    finally { setBusy(false); }
  }

  function control(key: Field) {
    const restricted = !!id && (key === 'status' || (key === 'organization_code' && !!data?.organization_code) ||
      (!platform && ['legal_name','organization_code','country'].includes(key)));
    const choices = key === 'country' ? Object.keys(zones) : key === 'time_zone' ? zones[form.country] || [] :
      key === 'status' ? (id ? [form.status] : ['Draft','Active']) : undefined;
    const props = { id: 'org-' + key, className: inputStyle, required: key !== 'address',
      disabled: busy || restricted || data?.status === 'Archived', value: form[key],
      'aria-invalid': !!errors[key], 'aria-describedby': errors[key] ? 'org-error-' + key : undefined };
    return <div key={key}>
      <label className="block text-xs font-bold text-white/60 mb-1" htmlFor={props.id}>{fields[key]}</label>
      {choices ? <select {...props} onChange={e => change(key,e.target.value)}>
        <option className={optionStyle} value="">Select {fields[key].toLowerCase()}</option>
        {choices.map(value => <option className={optionStyle} key={value} value={value}>{key === 'country' ? countries[value] : value}</option>)}
      </select> : <input {...props} type={key === 'contact_email' ? 'email' : key === 'contact_phone' ? 'tel' : 'text'}
        placeholder={key === 'contact_phone' ? '+971 50 123 4567' : undefined}
        autoComplete={key === 'contact_phone' ? 'tel' : undefined}
        minLength={key === 'name' ? 3 : undefined} maxLength={key === 'name' ? 100 : key === 'organization_code' ? 20 : undefined}
        pattern={key === 'organization_code' ? '[A-Z0-9\\-]{1,20}' : undefined}
        onChange={e => change(key,e.target.value)} />}
      {errors[key] && <p id={'org-error-' + key} className="text-xs text-rose-300 mt-1">{errors[key]}</p>}
    </div>;
  }

  const formError = errors.form || (Object.values(errors).some(Boolean) ? 'Review the highlighted fields.' : '');
  return <section className={onClose ? undefined : 'space-y-5'}>
    <header className={onClose ? 'sticky top-0 z-10 flex items-center justify-between gap-4 bg-[var(--color-surface)] px-6 pt-4 pb-3 sm:px-8' : undefined}>
      <h3 className="text-xl font-bold text-white">{id ? 'Organization profile' : 'Create organization'}</h3>
      {onClose && <button type="button" aria-label="Close" title="Close" onClick={onClose} disabled={busy}
        className="inline-flex h-11 w-11 shrink-0 items-center justify-center rounded-xl text-white/70 hover:bg-white/10 hover:text-white focus-visible:outline-2 focus-visible:outline-[var(--color-accent)] disabled:opacity-50">
        <X size={20} aria-hidden="true" />
      </button>}
    </header>
    <div className={onClose ? 'space-y-5 px-6 pb-6 sm:px-8 sm:pb-8' : 'space-y-5'}>
    {formError && <p role="alert" className="rounded-2xl bg-rose-500/10 p-3 text-sm text-rose-300">{formError}</p>}
    {message && <p role="status" className="text-sm text-white/80">{message}</p>}
    {!ready ? <div>{errors.form ? <Button onClick={() => setRetry(n => n + 1)}>Retry</Button> : 'Loading organization…'}</div> :
    <><form onSubmit={save} className="space-y-5">
      <fieldset className="grid gap-3 sm:grid-cols-2"><legend className="font-bold mb-2">General information</legend>
        {(['name','legal_name','display_name','organization_code','country','time_zone','status'] as Field[]).map(control)}</fieldset>
      <fieldset className="grid gap-3 sm:grid-cols-2"><legend className="font-bold mb-2">Contact details</legend>
        {(['contact_person','contact_email','contact_phone','address'] as Field[]).map(control)}</fieldset>
      {data?.status !== 'Archived' && <Button disabled={busy} type="submit">{id ? 'Save organization' : 'Create organization'}</Button>}
    </form>
    {id && data?.preferences && <PreferenceForm key={id} id={id} saved={data.preferences} types={connectorTypes}
      zone={data.time_zone} editable={!!data.can_edit_preferences} />}
    {id && data && <><section><h4 className="font-bold mb-2">Statistics</h4><p className="text-sm text-white/70">
      {data.clinics} clinics · {data.active_clinics} active clinics · {data.users} users</p></section>
      <section><h4 className="font-bold mb-2">Administrators</h4>{data.administrators?.length ?
        <ul className="text-sm text-white/70">{data.administrators.map(a => <li key={a.id}>{a.name} · {a.email} · {a.active ? 'Active' : 'Inactive'}</li>)}</ul> :
        <p className="text-sm text-white/60">No administrators assigned.</p>}
      {platform && data.status === 'Active' && <form onSubmit={invite} className="flex flex-wrap items-end gap-2 mt-3">
        <label className="text-sm">Administrator email<input required type="email" value={inviteEmail} onChange={e => setInviteEmail(e.target.value)} className={inputStyle}/></label>
        <Button type="submit" disabled={busy} variant="secondary">Invite administrator</Button></form>}</section></>}
    </>}
    </div>
  </section>;
}
