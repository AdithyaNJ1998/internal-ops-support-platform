import { useSyncExternalStore } from 'react';
import type { AnchorHTMLAttributes, MouseEvent } from 'react';

// Tiny client-side router so screens can share in-memory state without a page reload.
// Swap for react-router if the app grows.
const listeners = new Set<() => void>();
let href = window.location.href;

function emit() {
  href = window.location.href;
  listeners.forEach((l) => l());
}

window.addEventListener('popstate', emit);

export function navigate(to: string) {
  window.history.pushState(null, '', to);
  window.scrollTo(0, 0);
  emit();
}

function subscribe(cb: () => void) {
  listeners.add(cb);
  return () => listeners.delete(cb);
}

export function useLocation() {
  const current = useSyncExternalStore(subscribe, () => href);
  const url = new URL(current);
  return { path: url.pathname, query: url.searchParams };
}

export function Link({ to, onClick, ...rest }: AnchorHTMLAttributes<HTMLAnchorElement> & { to: string }) {
  function handle(e: MouseEvent<HTMLAnchorElement>) {
    onClick?.(e);
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey) return;
    e.preventDefault();
    navigate(to);
  }
  return <a href={to} onClick={handle} {...rest} />;
}
