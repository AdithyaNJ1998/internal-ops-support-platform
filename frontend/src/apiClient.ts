// Fetch wrapper for the backend: bearer token, JSON in and out, and FastAPI error bodies
// ({"detail": "..."}) turned into plain messages. Staff and customer sessions use separate
// tokens so they never mix. Tokens live in localStorage so a new tab stays signed in.
import { API_BASE } from './config';

export type Who = 'staff' | 'customer';
const KEYS: Record<Who, string> = { staff: 'voushify-staff-token', customer: 'voushify-customer-token' };
const memory: Record<Who, string | null> = { staff: null, customer: null };

export function getToken(who: Who): string | null {
  try {
    return localStorage.getItem(KEYS[who]);
  } catch {
    return memory[who];
  }
}

export function setToken(who: Who, token: string | null) {
  memory[who] = token;
  try {
    if (token) localStorage.setItem(KEYS[who], token);
    else localStorage.removeItem(KEYS[who]);
  } catch {
    // Storage blocked: the token stays in memory for this page.
  }
}

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

const unauthorized: Partial<Record<Who, () => void>> = {};
export function onUnauthorized(who: Who, fn: () => void) {
  unauthorized[who] = fn;
}

function messageFrom(body: unknown, status: number): string {
  if (body && typeof body === 'object' && 'detail' in body) {
    const detail = (body as { detail: unknown }).detail;
    if (typeof detail === 'string') return detail;
  }
  if (status === 401) return 'Please sign in again.';
  if (status === 403) return 'You do not have permission to do that.';
  if (status === 404) return 'Not found.';
  if (status === 429 || status === 503) return 'The service is busy. Please try again in a moment.';
  if (status >= 500) return 'The server had a problem. Please try again.';
  return 'Something went wrong.';
}

async function send(who: Who, method: string, path: string, body?: unknown, form?: FormData): Promise<Response> {
  const headers: Record<string, string> = {};
  const token = getToken(who);
  if (token) headers.Authorization = `Bearer ${token}`;
  let payload: BodyInit | undefined;
  if (form) payload = form;
  else if (body !== undefined) {
    headers['Content-Type'] = 'application/json';
    payload = JSON.stringify(body);
  }
  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, { method, headers, body: payload });
  } catch {
    throw new Error('Cannot reach the server. Check that the backend is running.');
  }
  if (!res.ok) {
    let parsed: unknown = null;
    try {
      parsed = await res.json();
    } catch {
      // not JSON
    }
    if (res.status === 401 && token) unauthorized[who]?.();
    throw new ApiError(messageFrom(parsed, res.status), res.status);
  }
  return res;
}

export async function request<T>(who: Who, method: string, path: string, body?: unknown): Promise<T> {
  const res = await send(who, method, path, body);
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

export async function upload<T>(who: Who, path: string, form: FormData): Promise<T> {
  const res = await send(who, 'POST', path, undefined, form);
  return (await res.json()) as T;
}

// Save a file the API sends (e.g. a CSV) with the auth header, under the given name.
export async function download(who: Who, path: string, fileName: string): Promise<void> {
  const res = await send(who, 'GET', path);
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement('a');
  a.href = url;
  a.download = fileName;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

// Private images: fetched with the auth header and shown from a blob URL (never a public link).
export async function blobUrl(who: Who, path: string): Promise<string> {
  const res = await send(who, 'GET', path);
  return URL.createObjectURL(await res.blob());
}

export function query(params: Record<string, string | number | null | undefined>): string {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== '') q.set(k, String(v));
  const text = q.toString();
  return text ? `?${text}` : '';
}
