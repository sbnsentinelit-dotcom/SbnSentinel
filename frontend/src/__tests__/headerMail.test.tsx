import React, { useState } from 'react';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, expect, test, vi } from 'vitest';
import { HeaderMail } from '../components/CommandCenter/HeaderMail';
import { fetchWithAuth } from '../utils/fetchWithAuth';

vi.mock('../utils/fetchWithAuth', () => ({ fetchWithAuth: vi.fn() }));
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.resetAllMocks(); });
const json = (body: unknown) => new Response(JSON.stringify(body));
function Header() {
  const [open, setOpen] = useState(false);
  return <HeaderMail clinic="a" me={1} open={open} toggle={() => setOpen(!open)} close={() => setOpen(false)}
    canAnnounce={false} canDirect canMarkRead clinicSelector={null} />;
}
test('inbox previews preserve unread until incoming bubbles are visible in the selected thread', async () => {
  const ids: number[][] = [];
  const newRow = { id: 51, sender_id: 2, recipient_id: 1, text: 'Synthetic note', sender_name: 'QA Peer',
    created_at: '2026-11-01T12:00:00Z', unread: true };
  let seen: IntersectionObserverCallback | undefined;
  vi.stubGlobal('IntersectionObserver', class {
    constructor(callback: IntersectionObserverCallback) { seen = callback; }
    observe() {} disconnect() {}
  });
  const api = vi.mocked(fetchWithAuth);
  api.mockImplementation(async (url, options) => {
    if (url.includes('/inbox?')) return json({ unread_count: ids.length ? 1 : 2, items: [newRow] });
    if (url.includes('/contacts?')) return json([{id: 2, name: 'QA Peer', role: 'Staff User'}]);
    if (url.includes('/messages?')) {
      expect(url).toContain('peer_id=2');
      return json({ messages: url.includes('after=') ? [] : [newRow], next_after: 51, next_before: 51, has_more: false });
    }
    if (url.includes('/read?')) {
      const body = JSON.parse(String(options?.body));
      expect(body.peer_id).toBe(2);
      ids.push(body.message_ids);
      return json({ read: 1 });
    }
    throw Error('Unexpected request ' + url);
  });
  render(<Header/>);
  await screen.findByLabelText('2 unread');
  fireEvent.click(screen.getByLabelText('Open team messages'));
  fireEvent.click(await screen.findByRole('button', {name: /QA Peer/}));
  const modal = await screen.findByRole('dialog', {name: 'Quick chat'});
  const note = await within(modal).findByText('Synthetic note');
  await waitFor(() => expect(seen).toBeTypeOf('function'));
  expect(ids).toEqual([]);
  const target = note.closest('[data-unread-id]')!;
  const intersection = (ratio: number) => seen!([{target, isIntersecting: ratio > 0, intersectionRatio: ratio} as IntersectionObserverEntry], {} as IntersectionObserver);
  act(() => intersection(0));
  expect(ids).toEqual([]);
  await act(async () => intersection(1));
  await screen.findByLabelText('1 unread');
  expect(ids).toEqual([[51]]);
  expect(within(modal).getByText('Presence · Not in V1')).toBeTruthy();
});
