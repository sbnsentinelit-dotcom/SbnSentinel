
import { authStorage, clearLogin } from '@/utils/authStorage';
export class ApiError extends Error {
  public status: number;
  public data: any;

  constructor(status: number, message: string, data?: any) {
    super(message);
    this.status = status;
    this.data = data;
  }

  static async fromResponse(res: Response): Promise<ApiError> {
    let data;
    try {
      data = await res.json();
    } catch {
      data = null;
    }
    return new ApiError(res.status, data?.detail || data?.message || res.statusText, data);
  }
}

export const fetchWithAuth = async (url: string | URL, options: RequestInit = {}) => {
  const token = authStorage().getItem('token');
  const API = process.env.NEXT_PUBLIC_BACKEND_URL || '';
  
  // Resolve URL and safely strip accidental undefined prefix
  let resolvedUrl = typeof url === 'string' ? url : url.toString();
  if (resolvedUrl.startsWith('undefined')) {
    resolvedUrl = resolvedUrl.replace(/^undefined/, '');
  }
  if (!resolvedUrl.startsWith('http://') && !resolvedUrl.startsWith('https://')) {
    if (!resolvedUrl.startsWith('/')) {
      resolvedUrl = `/${resolvedUrl}`;
    }
    resolvedUrl = `${API}${resolvedUrl}`;
  }
  
  const parsedUrl = new URL(resolvedUrl.toString(), window.location.origin);
  const isApprovedOrigin = parsedUrl.origin === window.location.origin || (API && parsedUrl.origin === new URL(API).origin);

  const clinicalPath = /^\/api\/v1\/(patient-flow|patients|insurance|severity)(\/|$)/.test(parsedUrl.pathname)
    || (/^\/api\/v1\/encounters(\/|$)/.test(parsedUrl.pathname)
      && !/\/(revenue-overview|export|seed-dubai)(\/|$)/.test(parsedUrl.pathname));
  if (isApprovedOrigin && clinicalPath && !parsedUrl.searchParams.has('clinic_id') && !parsedUrl.searchParams.has('org_id')) {
    try {
      const identity = JSON.parse(authStorage().getItem('user') || '{}');
      const selected = identity.id && sessionStorage.getItem('clinical-clinic:' + identity.id);
      if (selected) { parsedUrl.searchParams.set('clinic_id', selected); resolvedUrl = parsedUrl.toString(); }
    } catch { /* The server requires a valid scope on every protected operation. */ }
  }
  const headers = new Headers(options.headers || {});
  
  // F-30: Never forward bearer tokens to unapproved origins
  if (token && isApprovedOrigin) {
    headers.set('Authorization', `Bearer ${token}`);
  }

  const response = await fetch(resolvedUrl, {
    ...options,
    headers
  });

  // SIAME: Session expiration handling. The server says why a session ended (idle, password change,
  // suspension...); the sign-in screen shows that reason instead of a silent return to the login page.
  if (response.status === 401) {
    try {
      const body = await response.clone().json();
      const { signOutMessage, SIGNOUT_REASON_KEY } = await import('./sessionActivity');
      const message = signOutMessage(body?.detail);
      if (message) sessionStorage.setItem(SIGNOUT_REASON_KEY, message);
    } catch { /* no reason to show */ }
    clearLogin();
    window.location.href = '/'; // Redirect to login
  }
  
  // F-30: Reject non-OK status before JSON parsing
  if (!response.ok) {
    throw await ApiError.fromResponse(response);
  }

  return response;
};
