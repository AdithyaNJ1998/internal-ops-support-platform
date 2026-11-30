import { request } from './apiClient';
import type { Category } from './types';
import { setTopicLabels } from './types';

// Refresh the topic labels every Ops screen uses (called once by the Ops nav, and after each edit on
// the Categories page). Keeps the built-in labels if the list cannot be loaded.
export async function loadTopicLabels(list?: Category[]) {
  try {
    setTopicLabels(list ?? (await request<Category[]>('staff', 'GET', '/staff/categories')));
  } catch {
    // ignore: built-in labels stay
  }
}
