import { useEffect } from 'react';

// Sets the browser tab title for the current page, e.g. "My tickets · Voushify".
export function usePageTitle(title: string, app: 'Voushify' | 'Voushify Ops' = 'Voushify') {
  useEffect(() => {
    document.title = `${title} · ${app}`;
  }, [title, app]);
}
