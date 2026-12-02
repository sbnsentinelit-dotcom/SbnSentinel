/**
 * MS-001 remediation review (ad8c6f2), "code mein bachi hui cheezein": no fixed record counts on the
 * Clinical Logs and Patient Directory screens, and the Infrastructure Settings fields that are not saved
 * in V1 are read-only, marked Not in V1 and carry no key.
 */
import React from 'react';
import { render, screen, fireEvent, waitFor, act } from '@testing-library/react';
import { describe, test, expect, beforeEach, vi } from 'vitest';
import { Provider } from 'react-redux';
import { store } from '../store';
import { ClinicalLogsView } from '../components/CommandCenter/ClinicalLogsView';
import { PatientFlowView } from '../components/CommandCenter/PatientFlowView';
import { SuperAdminPanel } from '../components/CommandCenter/SuperAdminPanel';

Object.defineProperty(window, 'matchMedia', {
  writable: true,
  value: vi.fn().mockImplementation((query: string) => ({ matches: false, media: query, onchange: null,
    addListener: vi.fn(), removeListener: vi.fn(), addEventListener: vi.fn(), removeEventListener: vi.fn(),
    dispatchEvent: vi.fn() })),
});
vi.mock('next/navigation', () => ({ useRouter: () => ({ push: vi.fn(), replace: vi.fn() }) }));

type Call = { url: string; method: string };
let calls: Call[] = [];

function json(data: any, status = 200, headers: Record<string, string> = {}) {
  return Promise.resolve(new Response(JSON.stringify(data),
    { status, headers: { 'Content-Type': 'application/json', ...headers } }));
}

function install(handler: (url: string, method: string) => Promise<Response> | undefined) {
  global.fetch = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const url = typeof input === 'string' ? input : input.toString();
    const method = (init?.method || 'GET').toUpperCase();
    calls.push({ url, method });
    return handler(url, method) || json([]);
  }) as unknown as typeof fetch;
}

const encounter = (id: string) => ({ id, patient_name: `Patient ${id}`, provider: 'Dr Fixture', date: '2026-11-28',
  diagnosis: 'Checkup', billing_status: 'Pending', billing_amount: 100 });

beforeEach(() => {
  calls = [];
  localStorage.setItem('token', 'tkn');
  localStorage.setItem('userRole', 'Organization Administrator');
});

describe('MS-001 review leftovers', () => {
  test('Clinical Logs counts what the server returned when the total header is missing (never 789)', async () => {
    install(url => (url.includes('/api/v1/encounters?') ? json([encounter('E-1'), encounter('E-2')]) : undefined));
    render(<ClinicalLogsView />);
    await waitFor(() => expect(document.body.textContent).toMatch(/of\s*2\s*Encounters/));
    expect(document.body.textContent).not.toContain('789');
  });

  test('Clinical Logs shows the server total and the demo button names no fixed count', async () => {
    let seeded = false;
    install((url, method) => {
      if (url.includes('/encounters/seed-dubai') && method === 'POST') {
        seeded = true;
        return json({ status: 'success', encounters_count: 12, clinic_id: 'DXB-CLINIC-01' });
      }
      if (url.includes('/api/v1/encounters?')) {
        return seeded ? json([encounter('E-9')], 200, { 'X-Total-Count': '12' }) : json([], 200, { 'X-Total-Count': '0' });
      }
      return undefined;
    });
    const toasts: string[] = [];
    window.addEventListener('show-sentinel-toast', (e: Event) => toasts.push((e as CustomEvent).detail.message));
    render(<ClinicalLogsView canSeed />);
    const button = await screen.findByRole('button', { name: 'Load UAE Clinic Dataset' });
    expect(document.body.textContent).not.toContain('789');
    await act(async () => { fireEvent.click(button); });
    await waitFor(() => expect(document.body.textContent).toMatch(/of\s*12\s*Encounters/));
    expect(toasts).toContain('Successfully synchronized 12 UAE clinical encounters.');
    expect(document.body.textContent).not.toContain('789');
  });

  test('the patient directory shows the server total, not a fixed 500', async () => {
    install(url => {
      if (url.includes('/api/v1/patients?')) {
        return json([{ patient_id: 'PAT-1', mrn: 'MRN-1', first_name: 'A', last_name: 'B', status: 'Active' }],
          200, { 'X-Total-Count': '37' });
      }
      return url.includes('/patient-flow') ? json({}) : undefined;
    });
    render(<Provider store={store}><PatientFlowView grants={new Set(['patients.get_all_uae_patients'])} /></Provider>);
    expect(await screen.findByText('UAE Patient Master Directory (37 Records)')).toBeTruthy();
    expect(screen.getByText('37 Records')).toBeTruthy();
    expect(screen.getByText(/37 UAE Patients \(Master Sheet\)/)).toBeTruthy();
    expect(screen.getByText(/Export CSV \(1 Patients\)/)).toBeTruthy();   // the export holds the rows on screen
    expect(document.body.textContent).not.toMatch(/\b500 (Records|UAE Patients|Patients)/);
  });

  test('Infrastructure Settings: unsaved fields are read-only, marked Not in V1, and hold no key', async () => {
    install(url => (url.endsWith('/api/v1/pasme/health') ? json({ maintenance_mode: false, metrics: {}, modules: {} }) : undefined));
    render(<SuperAdminPanel user={{ email: 'superadmin@sbnsentinel.com' }} onLogout={() => {}} />);
    const tab = await screen.findByRole('button', { name: /Infrastructure Settings/ }, { timeout: 4000 });
    await act(async () => { fireEvent.click(tab); });
    expect(await screen.findByText(/Not in V1: Platform Name, the LLM API key and the default LLM engine are not saved/)).toBeTruthy();
    for (const label of ['Platform Name (Not in V1)', 'Master LLM API Key (Not in V1)', 'Default LLM Engine (Not in V1)']) {
      const field = screen.getByLabelText(label) as HTMLInputElement | HTMLSelectElement;
      expect(field.disabled).toBe(true);
    }
    expect((screen.getByLabelText('Master LLM API Key (Not in V1)') as HTMLInputElement).value).toBe('');
    expect(document.body.innerHTML).not.toContain('sk-sentinel');
  });
});
