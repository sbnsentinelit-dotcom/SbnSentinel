/**
 * PR #8 MS-001 remediation, screen side: the heartbeat reports activity (never a read), "Sync Live
 * Data" runs the clinic's sync and shows the server's answer, Synced Encounters comes from the recorded
 * sync run, the organization can be edited, the profile cannot be edited before it has loaded, and the
 * controls outside V1 stay in place but disabled.
 */
import React from 'react';
import { render, screen, fireEvent, waitFor, act } from '@testing-library/react';
import { describe, test, expect, beforeEach, vi } from 'vitest';
import { startSessionHeartbeat } from '../utils/sessionActivity';
import { SettingsView } from '../components/CommandCenter/SettingsView';
import { SuperAdminPanel } from '../components/CommandCenter/SuperAdminPanel';
import { AuditLogsView } from '../components/CommandCenter/AuditLogsView';
import { UserProfileView } from '../components/CommandCenter/UserProfileView';

Object.defineProperty(window, 'matchMedia', {
  writable: true,
  value: vi.fn().mockImplementation((query: string) => ({ matches: false, media: query, onchange: null,
    addListener: vi.fn(), removeListener: vi.fn(), addEventListener: vi.fn(), removeEventListener: vi.fn(),
    dispatchEvent: vi.fn() })),
});
vi.mock('next/navigation', () => ({ useRouter: () => ({ push: vi.fn(), replace: vi.fn() }) }));

type Call = { url: string; method: string; body: any };
let calls: Call[] = [];

function json(data: any, status = 200) {
  return Promise.resolve(new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json' } }));
}

function install(handler: (url: string, method: string, body: any) => Promise<Response> | undefined) {
  global.fetch = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const url = typeof input === 'string' ? input : input.toString();
    const method = (init?.method || 'GET').toUpperCase();
    const body = init?.body ? JSON.parse(String(init.body)) : null;
    calls.push({ url, method, body });
    const listLike = url.includes('/clinics') || url.includes('/health') || url.includes('/integrations');
    return handler(url, method, body) || json(listLike ? [] : {});
  }) as unknown as typeof fetch;
}

beforeEach(() => {
  calls = [];
  localStorage.setItem('token', 'tkn');
  localStorage.setItem('userRole', 'Organization Administrator');
});

describe('PR #8 screens', () => {
  test.each(['settings-clinics', 'clinics'])('%s shows one clinic directory with working Add and Edit controls', async (menu) => {
    const row = { id: 'C-1', name: 'Harbor QA Clinic', status: 'Active', org_id: 'O-1' };
    install(url => {
      if (url.includes('/clinics/?')) return json([row]);
      if (url.endsWith('/clinics/C-1')) return json(row);
      if (url.endsWith('/registration-options')) return json({ parents: [{id:'O-1',name:'Harbor'}], countries:{AE:['Asia/Dubai']} });
    });
    render(<SettingsView activeMenuProp={menu} canCreateClinic />);

    expect(await screen.findAllByText('Harbor QA Clinic')).toHaveLength(1);
    expect(screen.getAllByRole('table')).toHaveLength(1);
    expect(screen.getAllByRole('heading', { name: 'Clinics & Facilities' })).toHaveLength(1);
    fireEvent.click(screen.getByRole('button', { name: 'Add Clinic' }));
    expect(screen.getByRole('heading', { name: 'Add New Clinic' })).toBeTruthy();
    fireEvent.click(await screen.findByRole('button', { name: 'Cancel' }));
    fireEvent.click(screen.getByRole('button', { name: 'Edit' }));
    expect(screen.getByRole('heading', { name: 'Edit Clinic' })).toBeTruthy();
    expect(await screen.findByDisplayValue('Harbor QA Clinic')).toBeTruthy();
  });

  test('the heartbeat reports activity to the activity endpoint, not a read', async () => {
    install(() => json({ recorded: true }));
    vi.useFakeTimers();
    try {
      const stop = startSessionHeartbeat();
      await vi.advanceTimersByTimeAsync(1_000);
      window.dispatchEvent(new MouseEvent('mousedown'));
      await vi.advanceTimersByTimeAsync(61_000);
      stop();
    } finally {
      vi.useRealTimers();
    }
    await waitFor(() => expect(calls.filter(c => c.url.endsWith('/api/v1/auth/activity')).length).toBe(1));
    const sent = calls.filter(c => c.url.endsWith('/api/v1/auth/activity'));
    expect(sent.length).toBe(1);
    expect(sent[0].method).toBe('POST');
    expect(calls.some(c => c.url.endsWith('/api/v1/auth/me'))).toBe(false);
  });

  test('Sync Live Data on a clinic without a connection shows the server answer and "Not synced"', async () => {
    install((url, method) => {
      if (url.endsWith('/api/v1/clinics')) return json([{ id: 'C-1', name: 'Clinic One', status: 'Active' }]);
      if (url.includes('/api/v1/reality/sync-status')) {
        return json({ clinic_id: 'C-1', configured: false, connections: [], last_run: null, last_success: null });
      }
      if (url.endsWith('/api/v1/reality/sync-clinic') && method === 'POST') {
        return json({ detail: 'No connection is configured for this clinic; nothing was synced.' }, 409);
      }
      return undefined;
    });
    render(<SettingsView activeMenuProp="integrations" />);
    await waitFor(() => expect(calls.some(c => c.url.includes('/reality/sync-status?clinic_id=C-1'))).toBe(true));
    expect(await screen.findByText('Not synced')).toBeTruthy();
    expect(screen.queryByText('Active Link')).toBeNull();          // no "Active Link" without a verified connection
    expect(screen.getAllByText('Not configured').length).toBeGreaterThanOrEqual(1);
    await act(async () => { fireEvent.click(screen.getByText('Sync Live Data')); });
    expect(await screen.findByText(/No connection is configured for this clinic; nothing was synced\./)).toBeTruthy();
    const sync = calls.find(c => c.url.endsWith('/api/v1/reality/sync-clinic'));
    expect(sync?.body).toEqual({ clinic_id: 'C-1' });
    expect(calls.some(c => c.url.includes('/encounters/seed-dubai'))).toBe(false);   // never the demo seed
    expect(screen.getByText('Not synced')).toBeTruthy();
  });

  test('Synced Encounters shows the last successful recorded sync, even after a failed one', async () => {
    const run = { run_id: 'R-1', status: 'succeeded', finished_at: '2026-11-28T09:00:00Z', imported_count: 12, error: null };
    const success = { operation_id: 'OP-1', status: 'succeeded', finished_at: '2026-11-28T09:00:00Z', connections: 1,
      succeeded: 1, failed: 0, imported_total: 12, runs: [run] };
    install((url, method) => {
      if (url.endsWith('/api/v1/clinics')) return json([{ id: 'C-1', name: 'Clinic One', status: 'Active' }]);
      if (url.includes('/api/v1/reality/sync-status')) {
        return json({ clinic_id: 'C-1', configured: true, connections: [{ verification: 'verified' }],
          last_run: run, last_success: run, last_operation: success, last_successful_operation: success });
      }
      if (url.endsWith('/api/v1/reality/sync-clinic') && method === 'POST') {
        const failedRun = { run_id: 'R-2', status: 'failed', finished_at: '2026-11-28T10:00:00Z', imported_count: null, error: 'Provider timed out' };
        const failedOp = { operation_id: 'OP-2', status: 'failed', finished_at: '2026-11-28T10:00:00Z', connections: 1,
          succeeded: 0, failed: 1, imported_total: 0, runs: [failedRun] };
        return json({ operation: failedOp, runs: [failedRun], clinic_id: 'C-1', configured: true,
          connections: [{ verification: 'verified' }], last_run: failedRun, last_success: run,
          last_operation: failedOp, last_successful_operation: success });
      }
      return undefined;
    });
    render(<SettingsView activeMenuProp="integrations" />);
    expect(await screen.findByText('12 Records')).toBeTruthy();
    expect(screen.getByText('Active Link')).toBeTruthy();
    await act(async () => { fireEvent.click(screen.getByText('Sync Live Data')); });
    expect(await screen.findByText(/Sync failed: Provider timed out/)).toBeTruthy();
    expect(screen.getByText('12 Records')).toBeTruthy();
  });

  // PR #8 re-audit A6: one action with two connections (3 + 5) shows 8 in the message and on the card,
  // immediately and after a refresh, with both runs named.
  test('one sync action with two connections shows one total in the message and on the card', async () => {
    const runs = [
      { run_id: 'R-A', status: 'succeeded', finished_at: '2026-11-28T09:00:01Z', imported_count: 3, error: null, operation_id: 'OP-8' },
      { run_id: 'R-B', status: 'succeeded', finished_at: '2026-11-28T09:00:02Z', imported_count: 5, error: null, operation_id: 'OP-8' },
    ];
    const op = { operation_id: 'OP-8', status: 'succeeded', finished_at: '2026-11-28T09:00:02Z', connections: 2,
      succeeded: 2, failed: 0, imported_total: 8, runs };
    let synced = false;
    install((url, method) => {
      if (url.endsWith('/api/v1/clinics')) return json([{ id: 'C-1', name: 'Clinic One', status: 'Active' }]);
      const status = { clinic_id: 'C-1', configured: true, connections: [{ verification: 'verified' }, { verification: 'verified' }],
        last_run: synced ? runs[1] : null, last_success: synced ? runs[1] : null,
        last_operation: synced ? op : null, last_successful_operation: synced ? op : null };
      if (url.includes('/api/v1/reality/sync-status')) return json(status);
      if (url.endsWith('/api/v1/reality/sync-clinic') && method === 'POST') {
        synced = true;
        return json({ operation: op, runs, ...status, last_run: runs[1], last_success: runs[1], last_operation: op,
          last_successful_operation: op });
      }
      return undefined;
    });
    const view = render(<SettingsView activeMenuProp="integrations" />);
    await waitFor(() => expect(calls.some(c => c.url.includes('/reality/sync-status?clinic_id=C-1'))).toBe(true));
    expect(await screen.findByText('Not synced')).toBeTruthy();
    await act(async () => { fireEvent.click(screen.getByText('Sync Live Data')); });
    expect(await screen.findByText(/Sync complete: 8 record\(s\) imported\./)).toBeTruthy();
    expect(screen.getByText('8 Records')).toBeTruthy();
    expect(screen.getByText(/run R-A succeeded \(3\).*run R-B succeeded \(5\)/)).toBeTruthy();
    view.unmount();                                                      // refresh: the card reads the server again
    render(<SettingsView activeMenuProp="integrations" />);
    expect(await screen.findByText('8 Records')).toBeTruthy();
    expect(screen.queryByText('5 Records')).toBeNull();
  });

  test('a sync action where one connection fails says so in the message and on the card', async () => {
    const runs = [
      { run_id: 'R-A', status: 'succeeded', finished_at: '2026-11-28T09:00:01Z', imported_count: 3, error: null },
      { run_id: 'R-B', status: 'failed', finished_at: '2026-11-28T09:00:02Z', imported_count: null, error: 'Provider timed out' },
    ];
    const op = { operation_id: 'OP-3', status: 'partial', finished_at: '2026-11-28T09:00:02Z', connections: 2,
      succeeded: 1, failed: 1, imported_total: 3, runs };
    install((url, method) => {
      if (url.endsWith('/api/v1/clinics')) return json([{ id: 'C-1', name: 'Clinic One', status: 'Active' }]);
      if (url.includes('/api/v1/reality/sync-status')) {
        return json({ clinic_id: 'C-1', configured: true, connections: [{ verification: 'verified' }], last_run: null,
          last_success: null, last_operation: null, last_successful_operation: null });
      }
      if (url.endsWith('/api/v1/reality/sync-clinic') && method === 'POST') {
        return json({ operation: op, runs, clinic_id: 'C-1', configured: true, connections: [{ verification: 'verified' }],
          last_run: runs[1], last_success: runs[0], last_operation: op, last_successful_operation: op });
      }
      return undefined;
    });
    render(<SettingsView activeMenuProp="integrations" />);
    await waitFor(() => expect(calls.some(c => c.url.includes('/reality/sync-status?clinic_id=C-1'))).toBe(true));
    expect(await screen.findByText('Not synced')).toBeTruthy();
    await act(async () => { fireEvent.click(screen.getByText('Sync Live Data')); });
    expect(await screen.findByText(/Sync partly complete: 3 record\(s\) imported; 1 of 2 connection\(s\) failed: Provider timed out/)).toBeTruthy();
    expect(screen.getByText('3 Records')).toBeTruthy();
    expect(screen.getByText(/1 of 2 connections failed/)).toBeTruthy();
  });

  test('platform invoice history follows the selected organization and only displays saved invoices', async () => {
    install(url => {
      if (url.endsWith('/api/v1/organizations')) return json([
        { id: 'SYN-A', name: 'Synthetic A', status: 'Active' },
        { id: 'SYN-B', name: 'Synthetic B', status: 'Active' },
      ]);
      if (url.endsWith('/billing/invoices?org_id=SYN-A')) return json([
        { id: 'fixture-invoice', amount: 32, currency: 'USD', date: 'Jan 1, 2026', status: 'Pending' },
      ]);
      if (url.endsWith('/billing/invoices?org_id=SYN-B')) return json([]);
      if (url.includes('/super-admin/stats')) return json({});
      if (url.endsWith('/pasme/health')) return json({ metrics: {}, modules: {} });
      return json([]);
    });
    render(<SuperAdminPanel user={{}} onLogout={() => {}} canReadInvoices />);
    fireEvent.click(await screen.findByRole('button', { name: /Subscriptions & Revenue/ }));
    const select = await screen.findByRole('combobox', { name: /Financial organization/ });
    await screen.findByRole('option', { name: 'Synthetic A' });
    expect(calls.some(call => call.url.includes('/billing/invoices'))).toBe(false);
    fireEvent.change(select, { target: { value: 'SYN-A' } });
    await screen.findByText('fixture-invoice');
    fireEvent.change(select, { target: { value: 'SYN-B' } });
    await screen.findByText('No invoices for this organization.');
    expect(screen.queryByText('fixture-invoice')).toBeNull();
    expect(screen.queryByText(/INV-2026-00/)).toBeNull();
  });

  test('the Platform Administrator edits an organization name and time zone', async () => {
    let org = { id: 'ORG-1', name: 'Org One', status: 'Active', users: 1, clinics: 1, country: 'US',
      time_zone: 'America/New_York', address: '', legal_name: 'Org One LLC', display_name: 'Org One',
      organization_code: 'ONE', contact_email: 'owner@example.org', contact_person: 'Org owner', contact_phone: '+12025550123' };
    install((url, method, body) => {
      if (url.endsWith('/registration-options')) return json({ countries: { US: ['America/New_York','America/Chicago'] } });
      if (url.endsWith('/api/v1/organizations') && method === 'GET') return json([org]);
      if (url.endsWith('/api/v1/organizations/ORG-1')) {
        if (method === 'PATCH') org = { ...org, ...body };
        return json(org);
      }
      if (url.endsWith('/api/v1/super-admin/stats')) return json({ total_clinics: 1 });
      if (url.endsWith('/api/v1/pasme/health')) return json({ maintenance_mode: false, metrics: {}, modules: {} });
      return json([]);
    });
    render(<SuperAdminPanel user={{ email: 'superadmin@sbnsentinel.com' }} onLogout={() => {}} />);
    const tab = await screen.findByRole('button', { name: /Clinics \(Tenants\)/ }, { timeout: 4000 });
    await act(async () => { fireEvent.click(tab); });
    await act(async () => { fireEvent.click(await screen.findByRole('button', { name: 'Edit Org One' })); });
    fireEvent.change(await screen.findByLabelText('Organization name'), { target: { value: 'Org One Renamed' } });
    fireEvent.change(screen.getByLabelText('Time zone'), { target: { value: 'America/Chicago' } });
    await act(async () => { fireEvent.click(screen.getByText('Save organization')); });
    const patch = calls.find(c => c.method === 'PATCH');
    expect(patch?.url).toMatch(/\/api\/v1\/organizations\/ORG-1$/);
    expect(patch?.body).toEqual({ name: 'Org One Renamed', time_zone: 'America/Chicago' });
    expect(await screen.findByText('Org One Renamed')).toBeTruthy();
  });

  test('Pending Approvals stays on screen and says it is not part of V1', async () => {
    install(url => url.endsWith('/api/v1/pasme/health') ? json({ maintenance_mode: false, metrics: {}, modules: {} }) : json([]));
    render(<SuperAdminPanel user={{ email: 'superadmin@sbnsentinel.com' }} onLogout={() => {}} />);
    const tab = await screen.findByRole('button', { name: /Pending Approvals/ }, { timeout: 4000 });
    await act(async () => { fireEvent.click(tab); });
    expect(await screen.findByText(/Not in V1: clinic self-registration and its approval are not part of this release/)).toBeTruthy();
    expect(screen.getByText('Pending Clinic Registrations')).toBeTruthy();
  });

  test('Audit Logs offers no export (not in V1; owner removed the control, MS-002 Q11)', async () => {
    install(() => json([]));
    render(<AuditLogsView />);
    expect(await screen.findByText('System Audit Logs')).toBeTruthy();
    expect(screen.queryByRole('button', { name: /Export Audit Log/ })).toBeNull();
    expect(calls.some(c => /export/i.test(c.url))).toBe(false);
  });

  test('the profile cannot be edited before the server copy has loaded', async () => {
    let release: (v: Response) => void = () => {};
    install(url => {
      if (url.endsWith('/api/v1/auth/me')) return new Promise<Response>(r => { release = r; });
      if (url.endsWith('/api/v1/auth/sessions')) return json({ idle_timeout_minutes: 30, sessions: [] });
      return undefined;
    });
    render(<UserProfileView />);
    const last = screen.getByLabelText('Last Name') as HTMLInputElement;
    expect(last.disabled).toBe(true);
    expect((screen.getByText('Save Changes').closest('button') as HTMLButtonElement).disabled).toBe(true);
    await act(async () => {
      release(new Response(JSON.stringify({ id: 7, email: 'a@clinic.example.com', full_name: 'Amina Khan', phone: '',
        role: 'Clinic Administrator', is_active: true }), { status: 200, headers: { 'Content-Type': 'application/json' } }));
    });
    await waitFor(() => expect((screen.getByLabelText('Last Name') as HTMLInputElement).disabled).toBe(false));
    expect((screen.getByLabelText('Last Name') as HTMLInputElement).value).toBe('Khan');
  });
});

test('draft and registration carry the clinic selected in a two-clinic organization', async () => {
  install((url, method) => {
    if (url.endsWith('/clinics')) return json([{id: 'c1', name: 'One', status: 'Active'}, {id: 'c2', name: 'Two', status: 'Active'}]);
    if (url.includes('/sync-status')) return json({configured: false, connections: [], last_run: null, last_success: null});
    if (url.endsWith('/reality/connect') && method === 'POST') return json({verification: 'registered_unverified'}, 201);
    return undefined;
  });
  render(<SettingsView activeMenuProp="integrations" />);
  const clinic = await screen.findByLabelText('Clinic to sync');
  fireEvent.change(clinic, {target: {value: 'c2'}});
  await act(async () => { fireEvent.click(screen.getByText('Save Draft')); });
  await act(async () => { fireEvent.click(screen.getByText('Save & Activate Integration')); });
  const registrations = calls.filter(c => c.url.endsWith('/reality/connect'));
  expect(registrations.map(c => c.body.clinic_id)).toEqual(['c2', 'c2']);
  expect(registrations[0].body.status).toBe('Draft');
});

describe('PR #8 re-audit A2: the screen follows the server idle rule', () => {
  const policy = (deadlineInMs: number, heartbeat = 15) => {
    const now = Date.now();
    return { idle_timeout_seconds: 60, heartbeat_seconds: heartbeat, server_time: new Date(now).toISOString(),
      idle_deadline_at: new Date(now + deadlineInMs).toISOString(), last_activity_at: new Date(now).toISOString() };
  };

  test('typing on a one-minute policy is reported every 15 s and the session stays open', async () => {
    vi.useFakeTimers();
    try {
      install(url => {
        if (url.endsWith('/api/v1/auth/session') || url.endsWith('/api/v1/auth/activity')) return json(policy(60_000));
        return undefined;
      });
      const stop = startSessionHeartbeat();
      await vi.advanceTimersByTimeAsync(100);
      for (let group = 0; group < 7; group++) {                 // seven groups of keystrokes, 9 s apart
        await vi.advanceTimersByTimeAsync(9_000);
        window.dispatchEvent(new KeyboardEvent('keydown', { key: 'a' }));
      }
      await vi.advanceTimersByTimeAsync(1_000);
      stop();
      const reports = calls.filter(c => c.url.endsWith('/api/v1/auth/activity'));
      expect(reports.length).toBeGreaterThanOrEqual(3);          // 63 s of typing, one report per 15 s at most
      expect(reports.length).toBeLessThanOrEqual(5);
      expect(localStorage.getItem('token')).toBe('tkn');         // never signed out
    } finally {
      vi.useRealTimers();
    }
  });

  test('an untouched screen asks the server at the deadline and opens sign-in on its answer', async () => {
    vi.useFakeTimers();
    const assigned: string[] = [];
    const original = window.location;
    Object.defineProperty(window, 'location', { configurable: true,
      value: { ...original, origin: original.origin, set href(v: string) { assigned.push(v); }, get href() { return original.href; } } });
    try {
      let reads = 0;
      install(url => {
        if (url.endsWith('/api/v1/auth/session')) {
          reads++;
          return reads === 1 ? json(policy(60_000)) : json({ detail: 'Session ended (idle_timeout)' }, 401);
        }
        return undefined;
      });
      const stop = startSessionHeartbeat();
      await vi.advanceTimersByTimeAsync(30_000);
      expect(reads).toBe(1);                                    // nothing before the deadline
      await vi.advanceTimersByTimeAsync(36_000);
      stop();
      expect(reads).toBe(2);                                    // one check once the deadline passed
      expect(assigned).toEqual(['/']);                          // to the sign-in screen, no click needed
      expect(localStorage.getItem('token')).toBeNull();         // protected state cleared
      expect(sessionStorage.getItem('signout_reason')).toMatch(/period without activity/);
      expect(calls.some(c => c.url.endsWith('/api/v1/auth/activity'))).toBe(false);
    } finally {
      Object.defineProperty(window, 'location', { configurable: true, value: original });
      vi.useRealTimers();
    }
  });

  test('a tab that comes back after the deadline checks at once', async () => {
    vi.useFakeTimers();
    try {
      let reads = 0;
      install(url => {
        if (url.endsWith('/api/v1/auth/session')) { reads++; return json(policy(reads === 1 ? 5_000 : 60_000)); }
        return undefined;
      });
      const stop = startSessionHeartbeat();
      await vi.advanceTimersByTimeAsync(100);
      vi.setSystemTime(Date.now() + 10 * 60_000);              // a suspended tab: timers did not run
      document.dispatchEvent(new Event('visibilitychange'));
      await vi.advanceTimersByTimeAsync(10);
      stop();
      expect(reads).toBe(2);
    } finally {
      vi.useRealTimers();
    }
  });
});



test('MS-002 billing uses the saved rows and distinguishes empty history from a failed load', async () => {
  let mode: 'paid' | 'empty' | 'error' = 'paid';
  install(url => {
    if (url.includes('/billing/subscription')) return json({plans: [], plan_id: null, payment_card: null});
    if (url.includes('/billing/invoices')) {
      if (mode === 'error') return json({detail: 'Unavailable'}, 503);
      return json(mode === 'paid' ? [{id: 'test-invoice', amount: 17.5, currency: 'USD', date: 'Nov 28, 2026', status: 'Pending'}] : []);
    }
    return json({});
  });
  const view = render(<SettingsView activeMenuProp="billing" billingView billingManage />);
  expect(await screen.findByText('test-invoice')).toBeTruthy();
  expect(screen.getByText('Pending')).toBeTruthy();
  expect(screen.queryByText('Paid')).toBeNull();
  mode = 'empty';
  view.rerender(<SettingsView activeMenuProp="general" billingView billingManage />);
  view.rerender(<SettingsView activeMenuProp="billing" billingView billingManage />);
  expect(await screen.findByText('No invoices yet.')).toBeTruthy();
  expect(screen.queryByText('test-invoice')).toBeNull();
  mode = 'error';
  view.rerender(<SettingsView activeMenuProp="general" billingView billingManage />);
  view.rerender(<SettingsView activeMenuProp="billing" billingView billingManage />);
  expect(await screen.findByText('Billing information could not be loaded.')).toBeTruthy();
  expect(screen.queryByText('No invoices yet.')).toBeNull();
});
