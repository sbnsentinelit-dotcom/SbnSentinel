import { authStorage } from '@/utils/authStorage';
/**
 * MS-001: the server ends a session after SESSION_IDLE_TIMEOUT_MINUTES without user activity. Ordinary
 * requests (polling the bell, loading a page) never extend it; only POST /auth/activity does.
 *
 * PR #8 re-audit (A2): the report interval comes from the server's idle rule (GET /auth/session):
 * a quarter of the limit, at most once a minute, so a person typing on a one-minute policy stays signed
 * in. The same rule gives the session's deadline: when it passes on a screen nobody touches, the screen
 * asks the server once, and on its 401 the protected page is cleared and the sign-in screen opens with
 * the reason, without a click. A tab that comes back from the background checks at once.
 */
const ACTIVITY_EVENTS = ['keydown', 'mousedown', 'touchstart', 'scroll', 'wheel'] as const;
/** Used until the server's rule is known (the previous fixed value). */
export const HEARTBEAT_EVERY_MS = 60_000;

export type SessionPolicy = {
  heartbeat_seconds: number;
  idle_timeout_seconds: number;
  server_time: string;
  idle_deadline_at: string | null;
};

const backend = () => process.env.NEXT_PUBLIC_BACKEND_URL || '';

export function startSessionHeartbeat(ping?: () => Promise<unknown>): () => void {
  if (typeof window === 'undefined') return () => {};
  let stopped = false;
  let lastActivity = 0;
  let lastPing = Date.now();
  let heartbeatMs = HEARTBEAT_EVERY_MS;
  let deadline: number | null = null;     // in this browser's clock
  let checking = false;
  let timer: number | undefined;

  const call = async (path: string, init?: RequestInit) => {
    const { fetchWithAuth } = await import('./fetchWithAuth');
    const res = await fetchWithAuth(`${backend()}${path}`, init);   // a 401 opens the sign-in screen
    try { return await res.json(); } catch { return null; }
  };
  const send = ping || (() => call('/api/v1/auth/activity', { method: 'POST' }));

  const learn = (policy: Partial<SessionPolicy> | null | undefined) => {
    if (stopped || !policy || typeof policy.heartbeat_seconds !== 'number') return;
    const every = Math.max(1_000, policy.heartbeat_seconds * 1000);
    if (policy.idle_deadline_at && policy.server_time) {
      // The server's deadline in this browser's clock (the two clocks need not agree).
      deadline = Date.parse(policy.idle_deadline_at) + (Date.now() - Date.parse(policy.server_time));
    }
    if (every !== heartbeatMs) {
      heartbeatMs = every;
      schedule();
    }
  };

  const confirmWithServer = async () => {
    if (checking || stopped || !authStorage().getItem('token')) return;
    checking = true;
    try { learn(await call('/api/v1/auth/session')); } catch { /* 401: fetchWithAuth signs out */ }
    finally { checking = false; }
  };

  const report = () => {
    lastPing = Date.now();
    Promise.resolve(send()).then(r => learn(r as Partial<SessionPolicy>)).catch(() => { /* 401 handled */ });
  };

  const tick = () => {
    if (stopped || !authStorage().getItem('token')) return;
    const now = Date.now();
    if (lastActivity > lastPing && now - lastPing >= heartbeatMs) report();
    else if (deadline !== null && now >= deadline + 1_000) confirmWithServer();
  };

  const onActivity = () => {
    lastActivity = Date.now();
    // Activity after a quiet spell is reported at once, not at the next tick (close to the deadline).
    if (!stopped && authStorage().getItem('token') && lastActivity - lastPing >= heartbeatMs) report();
  };
  const onVisible = () => {
    if (document.visibilityState === 'visible' && deadline !== null && Date.now() >= deadline) confirmWithServer();
  };
  ACTIVITY_EVENTS.forEach(evt => window.addEventListener(evt, onActivity, { passive: true, capture: true }));
  document.addEventListener('visibilitychange', onVisible);
  window.addEventListener('focus', onVisible);

  function schedule() {
    if (timer !== undefined) window.clearInterval(timer);
    // Several checks per heartbeat; never slower than every 15 s.
    timer = window.setInterval(tick, Math.min(15_000, Math.max(1_000, Math.floor(heartbeatMs / 3))));
  }
  schedule();
  if (!ping) confirmWithServer();

  return () => {
    stopped = true;
    if (timer !== undefined) window.clearInterval(timer);
    ACTIVITY_EVENTS.forEach(evt => window.removeEventListener(evt, onActivity, { capture: true }));
    document.removeEventListener('visibilitychange', onVisible);
    window.removeEventListener('focus', onVisible);
  };
}

const REASONS: Record<string, string> = {
  idle_timeout: 'You were signed out after a period without activity. Please sign in again.',
  expired: 'Your session expired. Please sign in again.',
  password_changed: 'Your password was changed. Please sign in again.',
  password_reset: 'Your password was reset. Please sign in with the new password.',
  role_changed: 'An administrator changed your access. Please sign in again.',
  access_removed: 'Your access was removed. Contact your administrator.',
  org_suspended: 'Your organization is suspended. Contact your platform administrator.',
  revoked: 'This session was signed out from another session. Please sign in again.',
  reauthenticate: 'Please sign in again.',
};

/** The sign-in screen's message for why the server ended a session ("Session ended (idle_timeout)"). */
export function signOutMessage(detail: string | null | undefined): string | null {
  if (!detail) return null;
  const match = /Session ended \(([a-z_]+)\)/.exec(detail);
  if (!match) return null;
  if (match[1] === 'logout') return null;
  return REASONS[match[1]] || 'Your session has ended. Please sign in again.';
}

export const SIGNOUT_REASON_KEY = 'signout_reason';
