import { useState } from 'react';
import type { FormEvent } from 'react';
import { request } from '../../apiClient';
import OpsNav from '../../components/OpsNav';
import { can, useSession } from '../../session';
import { loadTopicLabels } from '../../categories';
import { PLAN_LABELS, PLANS, type PlanKey } from '../../plans';
import type { Category } from '../../types';
import { errText, useApi } from '../../useApi';
import { usePageTitle } from '../../usePageTitle';
import './Categories.css';

type Draft = { label: string; group_label: string; description: string };

// Ticket categories (the Topic a customer picks on Contact support). Managers, Admins and Super Admins
// can add, rename, regroup, reorder and delete them. "Delete" hides a category: the API keeps it so old
// tickets keep their label, which is why deleted rows stay visible under "Show deleted".
// Plan visibility is stored on the category (`visible_plans`).
export default function Categories() {
  usePageTitle('Categories', 'Voushify Ops');
  const { staff: me } = useSession();
  const canEdit = can(me, 'manageCategories');
  const list = useApi(() => request<Category[]>('staff', 'GET', '/staff/categories'), []);
  const [editing, setEditing] = useState<string | null>(null);
  const [draft, setDraft] = useState<Draft>({ label: '', group_label: '', description: '' });
  const [form, setForm] = useState<Draft & {
    visible_plans: PlanKey[];
  }>({
    label: '',
    group_label: 'Other',
    description: '',
    visible_plans: [...PLANS],
  });
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [showDeleted, setShowDeleted] = useState(false);
  const items = list.data ?? [];

  const deletedCount = items.filter((c) => !c.is_active).length;
  const visibleItems = showDeleted ? items : items.filter((c) => c.is_active);

  async function run(fn: () => Promise<unknown>, done?: string) {
    setError(null);
    setNote(null);
    setBusy(true);
    try {
      await fn();
      const fresh = await request<Category[]>('staff', 'GET', '/staff/categories');
      list.setData(fresh);
      void loadTopicLabels(fresh);
      if (done) setNote(done);
      return true;
    } catch (e) {
      setError(errText(e));
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function create(e: FormEvent) {
    e.preventDefault();
    if (form.visible_plans.length === 0) {
      setError('Select at least one customer plan, or nobody will be able to choose this category.');
      return;
    }
    const ok = await run(() => request('staff', 'POST', '/admin/categories', form), `Added "${form.label.trim()}". Customers can pick it now.`);
    if (ok) setForm({
      label: '',
      group_label: 'Other',
      description: '',
      visible_plans: [...PLANS],
    });
  }

  async function save(key: string) {
    const ok = await run(() => request('staff', 'PATCH', `/admin/categories/${key}`, draft), 'Saved.');
    if (ok) setEditing(null);
  }

  // Delete = hide. The API keeps the row so tickets already using it still show its name.
  async function remove(c: Category) {
  const ok = window.confirm(
    `Delete "${c.label}"?\n\n` +
    `Customers will no longer be able to select this category. ` +
    `All associated tickets will automatically move to "Others".`
  );

  if (!ok) return;

  await run(
    () => request('staff', 'PATCH', `/admin/categories/${c.key}`, {
      is_active: false,
    }),
    `Deleted "${c.label}". Associated tickets moved to Others.`,
  );
}

  async function move(key: string, dir: -1 | 1) {
    const visibleKeys = visibleItems.map((c) => c.key);
    const index = visibleKeys.indexOf(key);
    const target = index + dir;
    if (index < 0 || target < 0 || target >= visibleKeys.length) return;
    const reordered = [...visibleKeys];
    const [row] = reordered.splice(index, 1);
    reordered.splice(target, 0, row);
    const visibleSet = new Set(visibleKeys);
    let cursor = 0;
    const next = items.map((c) => (visibleSet.has(c.key) ? reordered[cursor++] : c.key));
    await run(() => request('staff', 'PUT', '/admin/categories/order', { keys: next }), 'Order saved.');
  }

  async function restore(c: Category) {
    await run(
      () => request('staff', 'PATCH', `/admin/categories/${c.key}`, { is_active: true }),
      `"${c.label}" is back in the customer form.`,
    );
  }

  // Plan visibility (Reda, Nov): which plans may pick this category.
  async function togglePlan(key: string, plan: PlanKey, on: boolean) {
  if (key === 'uncategorized') return;
  const category = items.find((c) => c.key === key);
  if (!category) return;

  const current = category.visible_plans ?? [...PLANS];

  const next = on
    ? [...new Set([...current, plan])]
    : current.filter((p) => p !== plan);

  if (next.length === 0) {
    setError(`Leave at least one plan selected for "${category.label}", or customers on every plan will be unable to choose it.`);
    return;
  }

  await run(
    () => request('staff', 'PATCH', `/admin/categories/${key}`, {
      visible_plans: next,
    }),
    'Plan visibility updated.',
  );
}

  return (
    <>
      <OpsNav />
      <main className="ops-page">
        <section className="card">
          <div className="cat-head">
            <h2>Ticket categories</h2>
            <label className="checkbox small">
              <input type="checkbox" checked={showDeleted} onChange={(e) => setShowDeleted(e.target.checked)} />
              Show deleted ({deletedCount})
            </label>
          </div>
          <p className="muted small">
            Manage support categories and their customer plan visibility.
            Deleting a category automatically moves its associated tickets to Others.
          </p>
          {!canEdit && <p className="muted small">Your role can view this list but not change it.</p>}
          {list.error && <p className="error" role="alert">{list.error}</p>}
          {error && <p className="error" role="alert">{error}</p>}
          {note && <p className="muted" role="status">{note}</p>}
          {list.loading && !list.data && <p className="muted" role="status">Loading categories...</p>}
          {visibleItems.length > 0 && (
            <div className="table-wrap cat-scroll">
              <table className="ticket-table cat-table">
                <thead>
                  <tr>
                  <th>Category</th>
                  <th>Description</th>
                  <th>Eligible plans</th>
                  {canEdit && <th>Actions</th>}
                  </tr>
                </thead>
                <tbody>
                  {visibleItems.map((c) => {
                    const isEditing = editing === c.key;
                    const plans = c.visible_plans ?? [...PLANS];
                    return (
                      <tr key={c.key} className={c.is_active ? undefined : 'cat-row--hidden'}>
                        <td>
                          {isEditing
                            ? <input type="text" aria-label="Category name" maxLength={80} value={draft.label} onChange={(e) => setDraft({ ...draft, label: e.target.value })} />
                            : c.label}
                        </td>
                        <td>
                          {isEditing
                            ? <input type="text" aria-label="Description" maxLength={300} value={draft.description} onChange={(e) => setDraft({ ...draft, description: e.target.value })} />
                            : <span className="muted small">{c.description}</span>}
                        </td>
                        <td>
                            <span className="cat-plans">
                              {PLANS.map((p) => (
                                <label key={p} className="cat-plan" title={`${PLAN_LABELS[p]} customers can pick this`}>
                                  <input
                                    type="checkbox"
                                    checked={plans.includes(p)}
                                    disabled={!canEdit || busy || c.key === 'uncategorized'}
                                    onChange={(e) => togglePlan(c.key, p, e.target.checked)}
                                  />
                                  {PLAN_LABELS[p]}
                                </label>
                              ))}
                            </span>
                        </td>
                        {canEdit && (
                          <td>
                            {c.key === 'uncategorized' ? (
                              <span className="muted small">Permanent</span>                            ) : (
                            <div className="cat-actions">
                              <button type="button" className="btn btn-secondary btn-sm" aria-label={`Move ${c.label} up`} disabled={busy || visibleItems[0]?.key === c.key} onClick={() => void move(c.key, -1)}>Up</button>
                              <button type="button" className="btn btn-secondary btn-sm" aria-label={`Move ${c.label} down`} disabled={busy || visibleItems[visibleItems.length - 1]?.key === c.key} onClick={() => void move(c.key, 1)}>Down</button>
                              {isEditing ? (
                                <>
                                  <button type="button" className="btn btn-primary btn-sm" disabled={busy} onClick={() => void save(c.key)}>Save</button>
                                  <button type="button" className="btn btn-secondary btn-sm" onClick={() => setEditing(null)}>Cancel</button>
                                </>
                              ) : (
                                <>
                                  <button type="button" className="btn btn-secondary btn-sm"
                                    aria-label={`Edit ${c.label}`}
                                    title="Edit category"
                                    disabled={busy}
                                    onClick={() => { setEditing(c.key); setDraft({ label: c.label, group_label: c.group_label, description: c.description }); }}>
                                    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                                      <path d="m16 3 5 5L8 21H3v-5L16 3Z" />
                                      <path d="m13 6 5 5" />
                                    </svg>
                                  </button>
                                  {c.is_active ? (
                                    <button type="button" className="btn btn-secondary btn-sm btn-danger"
                                      aria-label={`Delete ${c.label}`}
                                      title="Delete category"
                                      disabled={busy}
                                      onClick={() => void remove(c)}>
                                      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                                        <path d="M3 6h18M8 6V4h8v2M5 6l1 15h12l1-15M10 10v7M14 10v7" />
                                      </svg>
                                    </button>
                                  ) : (
                                    <button type="button" className="btn btn-primary btn-sm" disabled={busy} onClick={() => void restore(c)}>
                                      Restore
                                    </button>
                                  )}
                                </>
                              )}
                               </div>
                              )}
                            </td>
                          )}
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
          <p className="muted small cat-note">
             Select the customer plans that can access each support category.
          </p>
          <datalist id="cat-groups">
            {[...new Set(items.map((c) => c.group_label))].map((g) => <option key={g} value={g} />)}
          </datalist>
        </section>
        {canEdit && (
          <section className="card">
            <h3>Add a category</h3>
              <p className="muted small">Create a new support category and manage its customer plan visibility in the table above.</p>            <form className="cat-form" onSubmit={create}>
              <label>Name<input type="text" required minLength={2} maxLength={80} value={form.label} onChange={(e) => setForm({ ...form, label: e.target.value })} /></label>
              <label>Group<input type="text" list="cat-groups" required minLength={2} maxLength={60} value={form.group_label} onChange={(e) => setForm({ ...form, group_label: e.target.value })} /></label>
              <label>Description<input type="text" maxLength={300} value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} /></label>
              <div className="cat-form-plans">
                <span>Eligible plans</span>
                <div className="cat-plans">
                  {PLANS.map((p) => (
                    <label key={p} className="cat-plan">
                      <input
                        type="checkbox"
                        checked={form.visible_plans.includes(p)}
                        disabled={busy}
                        onChange={(e) =>
                          setForm((prev) => ({
                            ...prev,
                            visible_plans: e.target.checked
                              ? [...new Set([...prev.visible_plans, p])]
                              : prev.visible_plans.filter((plan) => plan !== p),
                          }))
                        }
                      />
                      {PLAN_LABELS[p]}
                    </label>
                  ))}
                </div>
              </div>
              <button type="submit" className="btn btn-primary" disabled={busy}>Add</button>
            </form>
          </section>
        )}
      </main>
    </>
  );
}
