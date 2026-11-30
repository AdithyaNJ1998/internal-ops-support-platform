import type { KeyboardEvent } from 'react';

// Arrow keys move between tabs. Home/End jump to the ends. The caller focuses the newly selected tab.
export function onTabListKey<T extends string>(event: KeyboardEvent, ids: T[], current: T, pick: (id: T) => void) {
  const index = Math.max(0, ids.indexOf(current));
  let next = index;
  if (event.key === 'ArrowRight' || event.key === 'ArrowDown') next = (index + 1) % ids.length;
  else if (event.key === 'ArrowLeft' || event.key === 'ArrowUp') next = (index - 1 + ids.length) % ids.length;
  else if (event.key === 'Home') next = 0;
  else if (event.key === 'End') next = ids.length - 1;
  else return;
  event.preventDefault();
  pick(ids[next]);
}
