// Who is signed in: a staff member (Ops) and/or a customer (ticket pages). Small external stores.
import { useSyncExternalStore } from 'react';
import { getToken, onUnauthorized, request, setToken } from './apiClient';
import { navigate } from './router';
import type { CustomerMe, Permission, StaffMe } from './types';

interface State {
  staff: StaffMe | null;
  customer: CustomerMe | null;
  ready: boolean;
}

let state: State = { staff: null, customer: null, ready: false };
const listeners = new Set<() => void>();
function set(patch: Partial<State>) {
  state = { ...state, ...patch };
  listeners.forEach((l) => l());
}
function subscribe(cb: () => void) {
  listeners.add(cb);
  return () => listeners.delete(cb);
}

export function useSession() {
  return useSyncExternalStore(subscribe, () => state);
}

export function can(me: StaffMe | null, p: Permission) {
  return !!me && me.permissions.includes(p);
}

export async function hydrate() {
  const [staff, customer] = await Promise.all([
    getToken('staff') ? request<StaffMe>('staff', 'GET', '/auth/me').catch(() => null) : null,
    getToken('customer') ? request<CustomerMe>('customer', 'GET', '/customer/me').catch(() => null) : null,
  ]);
  if (!staff) setToken('staff', null);
  if (!customer) setToken('customer', null);
  set({ staff, customer, ready: true });
}

export async function staffLogin(email: string, password: string) {
  const r = await request<{ access_token: string; staff: StaffMe }>('staff', 'POST', '/auth/login', { email, password });
  setToken('staff', r.access_token);
  set({ staff: r.staff });
}

export function staffLogout() {
  setToken('staff', null);
  set({ staff: null });
  navigate('/ops/login');
}

// The handoff: Voushify sent the customer here with a short-lived token; trade it for a session.
export async function customerHandoff(token: string) {
  const r = await request<{ access_token: string; customer: CustomerMe }>('customer', 'POST', '/customer/session', { token });
  setToken('customer', r.access_token);
  set({ customer: r.customer });
}

export function customerLogout() {
  setToken('customer', null);
  set({ customer: null });
  navigate('/support/signed-out');
}

onUnauthorized('staff', () => {
  setToken('staff', null);
  set({ staff: null });
});
onUnauthorized('customer', () => {
  setToken('customer', null);
  set({ customer: null });
});

// Permissions can be changed by a Super Admin at any time; re-read them when the tab regains focus.
export async function refreshStaff() {
  if (!getToken('staff')) return;
  const staff = await request<StaffMe>('staff', 'GET', '/auth/me').catch(() => null);
  if (staff) set({ staff });
}
window.addEventListener('focus', () => void refreshStaff());
