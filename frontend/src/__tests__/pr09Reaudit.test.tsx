import React from 'react';
import { Provider } from 'react-redux';
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, test, vi } from 'vitest';
import { PatientFlowScreen } from '../components/CommandCenter/PatientFlowScreen';
import { TeamMessagingView } from '../components/CommandCenter/TeamMessagingView';
import { ApiError, fetchWithAuth } from '../utils/fetchWithAuth';
import { store } from '../store';

vi.mock('../utils/fetchWithAuth', async importOriginal => ({
  ...await importOriginal<typeof import('../utils/fetchWithAuth')>(), fetchWithAuth: vi.fn(),
}));
const fetcher = vi.mocked(fetchWithAuth);
const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200 });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); fetcher.mockReset(); localStorage.clear(); });

const read = 'patient_flow.get_patient_flow';
const edit = 'patient_flow.post_visit_status';
const call = 'patient_flow.post_visit_call';
const screenFor = (permissions: string[]) =>
  <Provider store={store}><PatientFlowScreen clinic="demo" grants={new Set(permissions)} /></Provider>;
const card = { display: '0', spark: [], trend: null, trend_good: null };
const queue = {
  clinic_id: 'demo', projection: 'queue', as_of: '2026-11-10T06:45:00Z', timezone: 'Asia/Dubai',
  cards: { checked_in: card, in_consultation: card, avg_wait: card, delayed: card },
  feed: { synced: false }, rooms: [], departments: [], suggestions: [], doctors: [],
  queue: [{ id: 'v1', visit_id: 'v1', patient_name: 'Fixture Patient', status: 'Waiting', stage_timestamps: {} }],
};

test('queue and workbook follow the dashboard clinic without a second clinic picker', async () => {
  const grants = new Set([read, 'patients.get_all_uae_patients', 'encounters.get_all_encounters']);
  const selected = (id: string) => <Provider store={store}>
    <PatientFlowScreen key={id} clinic={id} clinicName={`Clinic ${id}`} grants={grants} />
  </Provider>;
  fetcher.mockImplementation(async path => {
    const url = new URL(String(path), 'http://fixture.test');
    const id = url.searchParams.get('clinic_id');
    if (url.pathname.endsWith('/patients')) return json([{ patient_id: id, name: `Workbook ${id}` }]);
    if (url.pathname.endsWith('/encounters')) return json([]);
    return json({ ...queue, clinic_id: id, queue: [{ ...queue.queue[0], patient_name: `Queue ${id}` }] });
  });

  const view = render(selected('A'));
  for (const id of ['A', 'B']) {
    if (id === 'B') view.rerender(selected('B'));
    expect(await screen.findByText(`Workbook ${id}`)).toBeTruthy();
    expect(screen.getByText(`Clinic ${id}`)).toBeTruthy();
    expect(screen.queryByLabelText('Clinical workspace clinic')).toBeNull();
    if (id === 'B') expect(screen.queryByText('Workbook A')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Live Flow Queue' }));
    expect(await screen.findByText(`Queue ${id}`)).toBeTruthy();
    if (id === 'B') expect(screen.queryByText('Queue A')).toBeNull();
  }
});

test('auditor receives only the approved history projection; invalid history is unavailable', async () => {
  const evidence = { projection: 'audit_summary', clinic_id: 'demo', total: 0, actions: [] };
  fetcher.mockResolvedValueOnce(json(evidence));
  const view = render(screenFor([read]));
  expect(await screen.findByText('No visit actions recorded.')).toBeTruthy();
  expect(fetcher).toHaveBeenCalledTimes(1);
  fetcher.mockResolvedValueOnce(json({ ...evidence, actions: null }));
  view.rerender(screenFor([read]));
  expect((await screen.findByRole('alert')).textContent).toContain('Visit data unavailable');
});

test('auditor history uses the Patient Flow table and separates visit counts, actions and UTC times', async () => {
  const actions = [
    { action_id: 'a1', action_type: 'CALL_PATIENT', status: 'NO_ANSWER', created_at: '2026-11-30T04:05:00' },
    { action_id: 'a2', action_type: 'NOTIFY_PATIENT_DELAY', status: 'SENT', created_at: '2026-11-30T08:05:00+04:00' },
  ];
  fetcher.mockResolvedValueOnce(json({ projection: 'audit_summary', clinic_id: 'demo', total: 1, actions }));
  render(screenFor([read]));
  const table = await screen.findByRole('table', {name: 'Visit action history'});
  expect(screen.getByRole('heading', {name: 'Patient Flow'})).toBeTruthy();
  expect(screen.getByText('Visits in scope').nextElementSibling?.textContent).toBe('1');
  expect(screen.getByText('Actions shown').nextElementSibling?.textContent).toBe('2');
  expect(screen.getByRole('columnheader', {name: 'Recorded (UTC)'})).toBeTruthy();
  expect(screen.getByRole('cell', {name: 'No answer'})).toBeTruthy();
  expect(screen.getByRole('cell', {name: 'Notify patient delay'})).toBeTruthy();
  expect(Array.from(table.querySelectorAll('time'), time => time.dateTime))
    .toEqual(['2026-11-30T04:05:00.000Z', '2026-11-30T04:05:00.000Z']);
  expect(screen.queryByRole('button', {name: /Live Flow Queue|Master Sheet/})).toBeNull();
  expect(fetcher).toHaveBeenCalledTimes(1);
});

test('a refused clinic read shows the permission message and clears the previous result', async () => {
  fetcher.mockResolvedValueOnce(json({ projection: 'audit_summary', clinic_id: 'demo', total: 1, actions: [] }));
  const view = render(screenFor([read]));
  await screen.findByText('Visits in scope');
  fetcher.mockRejectedValueOnce(new ApiError(403, 'Access denied'));
  view.rerender(screenFor([read]));
  expect((await screen.findByRole('alert')).textContent).toContain('do not have permission');
  expect(screen.queryByText('Visits in scope')).toBeNull();
});

test('saving room chart details uses the authenticated encounter request and reports a refused save', async () => {
  const occupied = { ...queue, rooms: [{ name: 'QA Room', kind: 'consult', status: 'Occupied', visit_id: 'v1' }] };
  let denied = false;
  fetcher.mockImplementation(async (path, options) => {
    if (options?.method === 'PUT') {
      expect(path).toBe('/api/v1/encounters/v1');
      if (denied) throw new ApiError(403, 'Access denied');
      return json({});
    }
    return String(path).startsWith('/api/v1/encounters')
      ? json([{ id: 'v1', patient_name: 'Fixture Patient', clinical_notes: 'QA note' }])
      : json(occupied);
  });
  const toasts: CustomEvent[] = [];
  const capture = (event: Event) => toasts.push(event as CustomEvent);
  window.addEventListener('show-sentinel-toast', capture);
  try {
    render(screenFor([read, 'encounters.get_all_encounters', 'encounters.update_encounter']));
    fireEvent.click(await screen.findByText('QA Room', {exact: true}));
    fireEvent.click(await screen.findByRole('button', {name: 'Save Charting Details'}));
    await waitFor(() => expect(toasts.map(e => e.detail.type)).toEqual(['success']));
    denied = true;
    fireEvent.click(await screen.findByRole('button', {name: /Chart Notes Saved Successfully/}));
    await waitFor(() => expect(toasts.map(e => e.detail.type)).toEqual(['success', 'error']));
    expect(toasts[1].detail.message).toContain('Access denied');
    expect(screen.getByRole('button', {name: 'Save Charting Details'})).toBeTruthy();
  } finally {
    window.removeEventListener('show-sentinel-toast', capture);
  }
});

test('staff keep the queue when status editing and calling are revoked independently', async () => {
  fetcher.mockImplementation(async () => json(queue));
  const view = render(screenFor([read, edit, call]));
  expect(await screen.findByDisplayValue('Waiting')).toBeTruthy();
  expect(screen.getByRole('button', {name: 'Call'})).toBeTruthy();
  view.rerender(screenFor([read, call]));
  await waitFor(() => expect(screen.queryByDisplayValue('Waiting')).toBeNull());
  expect(screen.getByRole('button', {name: 'Call'})).toBeTruthy();
  view.rerender(screenFor([read]));
  await waitFor(() => expect(screen.queryByRole('button', {name: 'Call'})).toBeNull());
  expect(screen.getByText('Fixture Patient')).toBeTruthy();
});

test('chat drains forward pages on refresh and reconnect while retaining the older cursor', async () => {
  const sockets: FakeSocket[] = [];
  class FakeSocket {
    onopen?: () => void;
    onmessage?: () => void;
    onclose?: (event: {code: number}) => void;
    constructor() { sockets.push(this); }
    close() {}
  }
  vi.stubGlobal('WebSocket', FakeSocket);
  localStorage.setItem('token', 'synthetic-session');
  let latest = 4;
  const queries: URLSearchParams[] = [];
  fetcher.mockImplementation(async path => {
    const url = new URL(String(path), 'http://fixture.test');
    if (url.pathname.endsWith('/rooms')) return json([{id: 'demo', name: 'Demo clinic'}]);
    if (url.pathname.endsWith('/me')) return json({id: 1});
    if (url.pathname.endsWith('/contacts')) return json([{id: 2, name: 'Peer', role: 'Staff'}]);
    const params = url.searchParams;
    queries.push(params);
    const rows = Array.from({length: latest}, (_, i) => ({id: (i + 1) * 5, sender_id: 2,
      recipient_id: 1, created_at: '2026-11-10T06:45:00Z', text: 'fixture message ' + (i + 1)}));
    const after = params.get('after'), before = params.get('before');
    const candidates = rows.filter(row => after !== null ? row.id > Number(after) : before === null || row.id < Number(before));
    const page = after !== null ? candidates.slice(0, 3) : candidates.slice(-3);
    return json({messages: page, has_more: candidates.length > 3, next_before: page[0]?.id ?? null,
      next_after: page.at(-1)?.id ?? Number(after)});
  });
  render(<TeamMessagingView canAnnounce={false} />);
  fireEvent.click(await screen.findByRole('button', {name: /Peer/}));
  await screen.findByText('fixture message 2');
  latest = 13;
  await act(async () => { sockets[0].onmessage?.(); });
  await screen.findByText('fixture message 12');
  latest = 22;
  act(() => { sockets[0].onclose?.({code: 1006}); });
  await waitFor(() => expect(sockets).toHaveLength(2), {timeout: 3000});
  await act(async () => { sockets[1].onopen?.(); sockets[1].onmessage?.(); });
  await screen.findByText('fixture message 21');
  fireEvent.click(screen.getByRole('button', {name: 'Load older messages'}));
  await screen.findByText('fixture message 1');
  const texts = Array.from(document.querySelectorAll('p.whitespace-pre-wrap'), el => el.textContent);
  expect(texts).toEqual(Array.from({length: 22}, (_, i) => 'fixture message ' + (i + 1)));
  expect(queries.some(p => p.get('before') === '10')).toBe(true);
  expect(queries.every(p => p.get('paged') === 'true')).toBe(true);
});
