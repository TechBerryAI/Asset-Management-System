const API_BASE = import.meta.env.VITE_API_URL ?? '';

export class ApiError extends Error {
  status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
  }
}

function getToken(): string | null {
  return localStorage.getItem('token');
}

const SESSION_ENDED_KEY = 'ams.sessionEnded';
const SESSION_TOUCH_DELAY_MS = 60_000;

let backgroundActivity = 0;
let lastSessionTouchAt = 0;

/** List reloads mark their requests so they do not count as the user being active. */
export function beginBackgroundActivity() {
  backgroundActivity += 1;
}

export function endBackgroundActivity() {
  backgroundActivity = Math.max(0, backgroundActivity - 1);
}

/**
 * Tell the server the person is still here. The first input is sent at once,
 * then at most once a minute, so someone filling in a form is not treated as
 * idle. The 20-second list reload does not call this. The server still ends
 * the session after 2 idle hours and after 8 hours, whichever comes first.
 */
export function scheduleSessionTouch() {
  const token = getToken();
  const now = Date.now();
  if (!token || now - lastSessionTouchAt < SESSION_TOUCH_DELAY_MS) return;
  lastSessionTouchAt = now;
  void fetch(`${API_BASE}/api/auth/session/touch`, {
    method: 'POST',
    headers: { Authorization: `Bearer ${token}` },
  }).then(async (res) => {
    if (res.status !== 401) return;
    let idle = false;
    try {
      const data = await res.json();
      idle = typeof data?.detail === 'string' && data.detail.toLowerCase().includes('inactivity');
    } catch {
      /* empty body */
    }
    endSession(true, idle);
  }).catch(() => undefined);
}

/**
 * The server no longer accepts this sign-in (it expired, or the password was changed
 * elsewhere). Sign out and leave a note so the login page can say why.
 */
function endSession(hadToken: boolean, idle = false) {
  lastSessionTouchAt = 0;
  localStorage.removeItem('token');
  if (hadToken) {
    try {
      sessionStorage.setItem(SESSION_ENDED_KEY, idle ? 'idle' : '1');
    } catch {
      /* storage unavailable: the login page simply shows no note */
    }
  }
  if (!window.location.pathname.includes('/login')) {
    window.location.href = '/login';
  }
}

/** Why the last session ended on its own, once: 'ended' (expired or revoked) or 'idle'. */
export function takeSessionEndedNote(): 'ended' | 'idle' | null {
  try {
    const value = sessionStorage.getItem(SESSION_ENDED_KEY);
    sessionStorage.removeItem(SESSION_ENDED_KEY);
    if (value === 'idle') return 'idle';
    return value === '1' ? 'ended' : null;
  } catch {
    return null;
  }
}

function readDetail(data: unknown, fallback: string): string {
  if (!data || typeof data !== 'object') return fallback;
  const detail = (data as { detail?: unknown }).detail;
  if (typeof detail === 'string' && detail.trim()) return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((item: { loc?: unknown[]; msg?: string }) => {
        const loc = Array.isArray(item.loc)
          ? item.loc.filter((part) => part !== 'body').join('.')
          : '';
        const msg = item.msg || JSON.stringify(item);
        return loc ? `${loc}: ${msg}` : msg;
      })
      .join(', ');
  }
  return fallback;
}

export async function api<T>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  const headers = new Headers(options.headers || {});
  if (!headers.has('Content-Type') && !(options.body instanceof FormData)) {
    headers.set('Content-Type', 'application/json');
  }
  const token = getToken();
  if (token) headers.set('Authorization', `Bearer ${token}`);
  if (backgroundActivity > 0) headers.set('X-Session-Activity', 'background');

  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, { ...options, headers });
  } catch {
    throw new ApiError(
      'Cannot reach API. Make sure the backend is running (npm start / node start.js).',
      0,
    );
  }
  if (res.status === 401) {
    let idle = false;
    try {
      const data = await res.clone().json();
      const detail = data && typeof data === 'object' ? (data as { detail?: unknown }).detail : undefined;
      idle = typeof detail === 'string' && detail.toLowerCase().includes('inactivity');
    } catch {
      /* no body */
    }
    endSession(Boolean(token), idle);
    throw new ApiError('Unauthorized', 401);
  }
  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      detail = readDetail(await res.json(), detail);
    } catch {
      /* ignore */
    }
    throw new ApiError(detail, res.status);
  }
  if (res.status === 204) return undefined as T;
  const contentType = res.headers.get('content-type') || '';
  if (
    contentType.includes('text/csv') ||
    contentType.includes('application/pdf') ||
    contentType.includes('spreadsheetml') ||
    contentType.includes('ms-excel')
  ) {
    return (await res.blob()) as T;
  }
  return res.json();
}

export async function login(email: string, password: string): Promise<string> {
  const body = new URLSearchParams();
  body.set('username', email);
  body.set('password', password);
  let res: Response;
  try {
    res = await fetch(`${API_BASE}/api/auth/login`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
      body,
    });
  } catch {
    throw new ApiError(
      'Cannot reach API (status 0). Make sure the backend is running (npm start / node start.js).',
      0,
    );
  }
  if (!res.ok) {
    let detail = '';
    try {
      detail = readDetail(await res.json(), '');
    } catch {
      /* ignore */
    }
    if (res.status === 401) {
      throw new ApiError(detail || 'Incorrect email or password', 401);
    }
    if (res.status === 503) {
      throw new ApiError(detail || `Database is unavailable (${res.status}).`, 503);
    }
    throw new ApiError(detail || `Sign in failed (${res.status}).`, res.status);
  }
  const data = await res.json();
  localStorage.setItem('token', data.access_token);
  return data.access_token;
}

export async function checkHealth(): Promise<{ ok: boolean; status: number; message: string }> {
  try {
    const res = await fetch(`${API_BASE}/api/health`);
    if (res.ok) return { ok: true, status: res.status, message: 'ok' };
    let message = `Service unavailable (${res.status})`;
    try {
      message = readDetail(await res.json(), message);
    } catch {
      /* ignore */
    }
    return { ok: false, status: res.status, message };
  } catch {
    return {
      ok: false,
      status: 0,
      message: 'Cannot reach API (status 0). Make sure the backend is running (npm start / node start.js).',
    };
  }
}

/** Sign out here at once, then end the session on the server so the token is useless anywhere. */
export async function logout(): Promise<void> {
  const token = getToken();
  lastSessionTouchAt = 0;
  localStorage.removeItem('token');
  if (!token) return;
  try {
    await fetch(`${API_BASE}/api/auth/logout`, {
      method: 'POST',
      headers: { Authorization: `Bearer ${token}` },
    });
  } catch {
    /* offline: the token still expires on its own */
  }
}

/** Leave a note so the login page can say the user was signed out for being away. */
export function noteSignedOutForInactivity() {
  try {
    sessionStorage.setItem(SESSION_ENDED_KEY, 'idle');
  } catch {
    /* storage unavailable: the login page simply shows no note */
  }
}

/** Changing the password signs out every session, so keep this one going with the new token. */
export async function changePassword(currentPassword: string, newPassword: string): Promise<void> {
  const data = await api<{ access_token: string }>('/api/auth/change-password', {
    method: 'POST',
    body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
  });
  localStorage.setItem('token', data.access_token);
}

async function publicJson<T>(path: string, body: unknown): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
  } catch {
    throw new ApiError(
      'Cannot reach API. Make sure the backend is running (npm start / node start.js).',
      0,
    );
  }
  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      detail = readDetail(await res.json(), detail);
    } catch {
      /* ignore */
    }
    throw new ApiError(detail, res.status);
  }
  if (res.status === 204) return undefined as T;
  return res.json();
}

export function sendResetOtp(email: string) {
  return publicJson<{ message: string }>('/api/auth/forgot-password/send-otp', { email });
}

export function verifyResetOtp(email: string, otp: string) {
  return publicJson<{ reset_token: string; message: string }>(
    '/api/auth/forgot-password/verify-otp',
    { email, otp },
  );
}

export function resetPasswordWithToken(resetToken: string, newPassword: string) {
  return publicJson<{ message: string }>('/api/auth/forgot-password/reset', {
    reset_token: resetToken,
    new_password: newPassword,
  });
}

export async function fetchAuthorizedBlob(
  path: string,
  init?: { method?: string; json?: unknown },
): Promise<Blob> {
  const headers = new Headers();
  if (init?.json !== undefined) headers.set('Content-Type', 'application/json');
  const token = getToken();
  if (token) headers.set('Authorization', `Bearer ${token}`);
  if (backgroundActivity > 0) headers.set('X-Session-Activity', 'background');

  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, {
      headers,
      method: init?.method,
      body: init?.json !== undefined ? JSON.stringify(init.json) : undefined,
    });
  } catch {
    throw new ApiError(
      'Cannot reach API. Make sure the backend is running (npm start / node start.js).',
      0,
    );
  }
  if (res.status === 401) {
    endSession(Boolean(token));
    throw new ApiError('Unauthorized', 401);
  }
  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      detail = readDetail(await res.json(), detail);
    } catch {
      /* ignore */
    }
    throw new ApiError(detail, res.status);
  }
  return res.blob();
}

export function triggerBlobDownload(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

export async function downloadFile(path: string, filename: string, init?: { method?: string; json?: unknown }) {
  triggerBlobDownload(await fetchAuthorizedBlob(path, init), filename);
}

export { API_BASE };
