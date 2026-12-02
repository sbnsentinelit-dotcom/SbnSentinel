import React from 'react';
import { configureStore } from '@reduxjs/toolkit';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { Provider } from 'react-redux';
import { afterEach, expect, test, vi } from 'vitest';
import { IntelligenceView } from '@/components/CommandCenter/IntelligenceView';
import { SignalFeed } from '@/components/CommandCenter/SignalFeed';
import signals, { addSignal, type SignalEvent } from '@/store/slices/signalSlice';
import { recordSignalReview } from '@/utils/signalReview';

vi.mock('@/components/CommandCenter/SeverityChecksCard', () => ({ SeverityChecksCard: () => null }));

const signal: SignalEvent = {
  id: 'synthetic-signal', type: 'Claim', source: 'QA', message: 'Synthetic claim review',
  recommended_action: 'Review claim', risk_level: 'High', status: 'active', timestamp: '2026-12-02T09:00:00Z',
};

function renderReview(View: typeof SignalFeed | typeof IntelligenceView, status: number) {
  const store = configureStore({ reducer: { signals } });
  store.dispatch(addSignal(signal));
  const request = vi.fn(async (url: string, init?: RequestInit) => {
    if (init?.method === 'POST') return Response.json({}, { status });
    const resource = new URL(url, window.location.origin).pathname;
    return Response.json(resource === '/api/v1/signals' || resource === '/api/v1/signals/' ? [signal] : {});
  });
  vi.stubGlobal('fetch', request);
  const events = vi.spyOn(window, 'dispatchEvent');
  render(<Provider store={store}><View /></Provider>);
  return { store, request, events };
}

afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); });

const cases = [
  { role: 'Read-Only Auditor', button: 'Acknowledge', action: 'acknowledge', View: SignalFeed },
  { role: 'Operations Manager', button: 'Dismiss', action: 'dismiss', View: IntelligenceView },
] as const;

test.each(cases)('$role gets a warning when the server denies $button and the signal stays active', async ({ View, button, action }) => {
  const { store, request, events } = renderReview(View, 403);
  fireEvent.click(screen.getByRole('button', { name: button }));
  await waitFor(() => expect(events).toHaveBeenCalledWith(expect.objectContaining({
    type: 'show-sentinel-toast',
    detail: { type: 'warning', message: `Access denied. You do not have permission to ${action} this signal.` },
  })));
  expect(request).toHaveBeenCalledWith(expect.stringContaining(`/signals/${signal.id}/${action}`), expect.objectContaining({ method: 'POST' }));
  expect(store.getState().signals.events).toEqual([signal]);
});

test.each(cases)('an authorized $button still updates the signal', async ({ View, button, action }) => {
  const { store, events } = renderReview(View, 200);
  fireEvent.click(screen.getByRole('button', { name: button }));
  await waitFor(() => expect(store.getState().signals.events).toEqual(
    action === 'acknowledge' ? [{ ...signal, status: 'acknowledged' }] : [],
  ));
  expect(events).not.toHaveBeenCalledWith(expect.objectContaining({ type: 'show-sentinel-toast' }));
});

test('a server error is not reported as a permission denial', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => Response.json({}, { status: 500 })));
  vi.spyOn(console, 'error').mockImplementation(() => {});
  const events = vi.spyOn(window, 'dispatchEvent');
  expect(await recordSignalReview(signal.id, 'dismiss')).toBe(false);
  expect(events).not.toHaveBeenCalledWith(expect.objectContaining({ type: 'show-sentinel-toast' }));
});
