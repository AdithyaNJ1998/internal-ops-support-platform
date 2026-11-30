import { useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { request } from '../../apiClient';
import Modal from '../../components/Modal';
import OpsNav from '../../components/OpsNav';
import { can, useSession } from '../../session';
import type { Permission, Role, RoleInfo, RolePermissionsMatrix, StaffMember } from '../../types';
import { errText, useApi } from '../../useApi';
import { usePageTitle } from '../../usePageTitle';

// Permission names, labels and groups come from the backend (permissions.PERMISSIONS), so a new action
// added there shows up here by itself.

export default function StaffManagement() {
  usePageTitle('Staff', 'Voushify Ops');
  const { staff: me } = useSession();
  const allowed = can(me, 'manageRoles');
  const list = useApi(() => (allowed ? request<StaffMember[]>('staff', 'GET', '/admin/staff') : Promise.resolve([])), [allowed]);
  const roles = useApi(() => request<RoleInfo[]>('staff', 'GET', '/roles'), []);
  const [form, setForm] = useState({ email: '', name: '', role: 'agent' as Role, password: '' });
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  // Roles this person may give: strictly below their own rank (the backend decides).
  const assignable = useApi(() => (allowed ? request<{ role: Role; label: string }[]>('staff', 'GET', '/admin/assignable-roles') : Promise.resolve([])), [allowed]);
  const roleOptions = assignable.data ?? [];
  // Bumped when a role is added or deleted, so the permission table below reloads.
  const [version, setVersion] = useState(0);
  const changed = () => { roles.reload(); assignable.reload(); setVersion((v) => v + 1); };

  async function patch(id: number, body: Partial<StaffMember> & { password?: string }) {
    setError(null);
    try {
      await request('staff', 'PATCH', `/admin/staff/${id}`, body);
      list.reload();
    } catch (e) {
      setError(errText(e));
    }
  }
  async function create(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setNote(null);
    if (!form.email.trim().toLowerCase().endsWith('@voushify.com')) return setError('Staff emails must end in @voushify.com.');
    try {
      await request('staff', 'POST', '/admin/staff', form);
      setNote(`Added ${form.email}. Share the starting password with them privately.`);
      setForm({ email: '', name: '', role: 'agent', password: '' });
      list.reload();
    } catch (err) {
      setError(errText(err));
    }
  }
  // Every change to an account is confirmed first. The inputs are controlled by the saved data,
  // so Cancel leaves the dropdown and checkbox as they were; only Confirm calls the API.
  type Pending =
    | { kind: 'role'; s: StaffMember; role: Role }
    | { kind: 'active'; s: StaffMember; active: boolean }
    | { kind: 'password'; s: StaffMember };
  const [pending, setPending] = useState<Pending | null>(null);
  const [newPw, setNewPw] = useState('');
  const roleLabel = (r: Role) => (roles.data ?? []).find((x) => x.role === r)?.label ?? r;
  function ask(p: Pending) {
    setError(null);
    setNote(null);
    setNewPw('');
    setPending(p);
  }
  async function confirmPending() {
    const p = pending;
    if (!p) return;
    if (p.kind === 'password' && newPw.length < 10) return;
    setPending(null);
    if (p.kind === 'role') await patch(p.s.id, { role: p.role });
    else if (p.kind === 'active') await patch(p.s.id, { is_active: p.active });
    else {
      await patch(p.s.id, { password: newPw });
      setNote(`Password reset for ${p.s.email}. Share it with them privately.`);
    }
    setNewPw('');
  }
  const pendingTitle = !pending ? '' : pending.kind === 'role'
    ? `Change ${pending.s.name} from ${roleLabel(pending.s.role)} to ${roleLabel(pending.role)}?`
    : pending.kind === 'active' ? `${pending.active ? 'Reactivate' : 'Deactivate'} ${pending.s.name}?`
    : `Reset password for ${pending.s.name}?`;
  const pendingText = !pending ? '' : pending.kind === 'role'
    ? 'Their access changes right away to what that role can do.'
    : pending.kind === 'active'
      ? (pending.active ? 'They will be able to sign in again.' : 'They will not be able to sign in, and their open tickets go back to the queue.')
      : 'Their old password stops working. Share the new one with them privately.';

  if (!allowed) {
    return (<><OpsNav /><main className="ops-page"><p className="card">Your role cannot manage staff.</p></main></>);
  }
  return (
    <>
      <OpsNav />
      <main className="ops-page">
        <section className="card">
          <h2>Staff</h2>
          <p className="muted small">You can manage staff below your own role ({me?.role_label}). Other rows are read-only.</p>
          {error && <p className="error" role="alert">{error}</p>}
          {note && <p className="muted" role="status">{note}</p>}
          <div className="table-wrap">
            <table className="ticket-table">
              <thead><tr><th>Name</th><th>Email</th><th>Role</th><th>Active</th><th><span className="sr-only">Actions</span></th></tr></thead>
              <tbody>
                {(list.data ?? []).map((s) => {
                  const locked = !s.can_manage;
                  return (
                    <tr key={s.id} className={locked ? 'row-locked' : undefined} title={locked ? (s.id === me?.id ? 'This is you' : 'Only someone above this role can change it') : undefined}>
                      <td>{s.name}</td>
                      <td>{s.email}</td>
                      <td>
                        <select value={s.role} disabled={locked} aria-label={`Role for ${s.name}`} onChange={(e) => ask({ kind: 'role', s, role: e.target.value as Role })}>
                          {(locked ? roles.data ?? [] : roleOptions).map((r) => <option key={r.role} value={r.role}>{r.label}</option>)}
                        </select>
                      </td>
                      <td>
                        <label className="checkbox">
                          <input type="checkbox" checked={s.is_active} disabled={locked} onChange={(e) => ask({ kind: 'active', s, active: e.target.checked })} />
                          {s.is_active ? 'Active' : 'Inactive'}
                        </label>
                      </td>
                      <td>{!locked && <button type="button" className="btn btn-secondary btn-sm" onClick={() => ask({ kind: 'password', s })}>Reset password</button>}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </section>
        <section className="card">
          <h3>Add a team member</h3>
          <form className="staff-form" onSubmit={create}>
            <label className="field"><span className="field-label">Name</span><input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} required /></label>
            <label className="field"><span className="field-label">Email</span><input type="email" placeholder="name@voushify.com" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} required /></label>
            <label className="field"><span className="field-label">Role</span>
              <select value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value as Role })}>
                {roleOptions.map((r) => <option key={r.role} value={r.role}>{r.label}</option>)}
              </select>
            </label>
            <label className="field"><span className="field-label">Starting password</span><input type="password" minLength={10} value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} required /></label>
            <button type="submit" className="btn btn-primary">Add</button>
          </form>
        </section>
        <RolesCard version={version} onChange={changed} />
        <RolePermissions version={version} onSaved={changed} />
        {pending && (
          <Modal labelledBy="staff-confirm-title" onClose={() => setPending(null)}>
            <h2 id="staff-confirm-title">{pendingTitle}</h2>
            <p className="muted small">{pendingText}</p>
            {pending.kind === 'password' && (
              <label className="field">
                <span className="field-label">New password (10+ characters)</span>
                <input type="password" minLength={10} value={newPw} autoComplete="new-password" onChange={(e) => setNewPw(e.target.value)} />
              </label>
            )}
            <div className="modal-actions">
              <button type="button" className="btn btn-secondary" onClick={() => setPending(null)}>Cancel</button>
              <button type="button" className="btn btn-primary" disabled={pending.kind === 'password' && newPw.length < 10} onClick={() => void confirmPending()}>Confirm</button>
            </div>
          </Modal>
        )}
      </main>
    </>
  );
}

// The role -> permission matrix, stored in our backend. Super Admin can edit it; everyone else reads it.
// The Super Admin column is locked so nobody can remove their own access.
function RolePermissions({ version, onSaved }: { version: number; onSaved: () => void }) {
  const m = useApi(() => request<RolePermissionsMatrix>('staff', 'GET', '/staff/role-permissions'), [version]);
  const [draft, setDraft] = useState<Record<string, Permission[]> | null>(null);
  // a role was added or deleted elsewhere on the page: start from the fresh table
  const [seen, setSeen] = useState(version);
  if (seen !== version) { setSeen(version); setDraft(null); }
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [assignmentBusy, setAssignmentBusy] = useState(false);

async function updateTicketAssignment(role: string, enabled: boolean) {
  setAssignmentBusy(true);
  setError(null);
  setNote(null);

  try {
    await request('staff', 'PATCH', `/admin/roles/${role}`, {
      handles_tickets: enabled,
    });

    const updated = await request<RolePermissionsMatrix>(
      'staff', 'GET', '/staff/role-permissions'
    );

    m.setData(updated);
    setNote('Ticket assignment eligibility updated.');
  } catch (e) {
    setError(errText(e));
  } finally {
    setAssignmentBusy(false);
  }
}
  const saveBtn = useRef<HTMLButtonElement>(null);
  const data = m.data;
  const editable = !!data?.can_edit;
  const current: Record<string, Permission[]> = draft ?? Object.fromEntries((data?.roles ?? []).map((r) => [r.role, r.permissions]));
  const dirty = !!draft && (data?.roles ?? []).some((r) => [...r.permissions].sort().join() !== [...(draft[r.role] ?? [])].sort().join());

  function toggle(role: string, p: Permission, on: boolean) {
    setNote(null);
    const list = current[role] ?? [];
    setDraft({ ...current, [role]: on ? [...list, p] : list.filter((x) => x !== p) });
  }
  // Tick or clear a whole permission group for one role (Reda, Nov: "global checkbox to select a sub section").
  function toggleGroup(role: string, group: string, on: boolean) {
    if (!data) return;
    setNote(null);
    const perms = info.filter((x) => x.group === group).map((x) => x.key);
    const list = new Set(current[role] ?? []);
    const allowedToAdd = (p: Permission) => list.has(p) || data.grantable.includes(p);
    for (const p of perms) {
      if (on) { if (allowedToAdd(p)) list.add(p); }
      else list.delete(p);
    }
    setDraft({ ...current, [role]: [...list] });
  }

  // Plain-words list of what Save would change, e.g. "Agent: remove Reply".
  const info = data?.permission_info ?? [];
  const label = (p: Permission) => info.find((x) => x.key === p)?.label ?? p;
  const changes: string[] = [];
  if (data && draft) {
    for (const r of data.roles) {
      if (!r.editable) continue;
      const next = draft[r.role] ?? [];
      for (const { key: p } of info) {
        const was = r.permissions.includes(p);
        const now = next.includes(p);
        if (was !== now) changes.push(`${r.label}: ${now ? 'add' : 'remove'} ${label(p)}`);
      }
    }
  }
  const groups = [...new Set(info.map((x) => x.group))];
  async function save() {
    setConfirming(false);
    if (!data || !draft) return;
    setBusy(true);
    setError(null);
    try {
      const roles = Object.fromEntries(data.roles.filter((r) => r.editable).map((r) => [r.role, draft[r.role] ?? []]));
      const saved = await request<RolePermissionsMatrix>('staff', 'PUT', '/staff/role-permissions', { roles });
      m.setData(saved);
      setDraft(null);
      setNote('Saved. Changes apply to everyone right away.');
      onSaved();
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card">
      <h3>What each role can do</h3>
      <p className="muted small">
        {editable
          ? 'You can change roles below your own, and only give permissions your role has. Super Admin always keeps every permission.'
          : 'Your role cannot change these.'}
      </p>
      {m.error && <p className="error" role="alert">{m.error}</p>}
      {error && <p className="error" role="alert">{error}</p>}
      {note && <p className="muted" role="status">{note}</p>}
      {data && (
        <div className="table-wrap perm-scroll">
          <table className="perm-table">
            <thead><tr><th>Permission</th>{data.roles.map((r) => <th key={r.role} className={r.editable ? undefined : 'col-locked'}>{r.label}{!r.editable && editable ? ' (locked)' : ''}</th>)}</tr></thead>
            <tbody>
              <tr>
                <td>Gets tickets (auto-assigned)</td>
                {data.roles.map((r) => (
                  <td key={r.role} className={r.editable ? undefined : 'col-locked'}>
                    <input
                      type="checkbox"
                      checked={r.handles_tickets}
                      disabled={!editable || !r.editable || busy || assignmentBusy || dirty}
                      aria-label={`${r.label}: gets tickets`}
                      onChange={(e) => {
                        const enabled = e.target.checked;
                        const message = enabled
                          ? `Enable automatic ticket assignment for ${r.label}?`
                          : `Disable ticket assignment for ${r.label}? Existing open tickets may be reassigned.`;

                        if (window.confirm(message)) {
                          void updateTicketAssignment(r.role, enabled);
                        }
                    }}
                  />
                </td>
        ))}
  </tr>
  {groups.flatMap((g) => [
                <tr key={`g-${g}`} className="perm-group">
                  <th>{g}</th>
                  {data.roles.map((r) => {
                    const perms = info.filter((x) => x.group === g).map((x) => x.key);
                    const on = perms.filter((p) => (current[r.role] ?? []).includes(p)).length;
                    const all = perms.length > 0 && on === perms.length;
                    return (
                      <th key={r.role} className={r.editable ? undefined : 'col-locked'}>
                        {editable && r.editable && (
                          <input
                            type="checkbox"
                            checked={all}
                            disabled={busy}
                            aria-label={`${r.label}: select all ${g}`}
                            title={`${all ? 'Clear' : 'Select'} every "${g}" permission for ${r.label}`}
                            onChange={(e) => toggleGroup(r.role, g, e.target.checked)}
                          />
                        )}
                      </th>
                    );
                  })}
                </tr>,
                ...info.filter((x) => x.group === g).map(({ key: p }) => (
                <tr key={p}>
                  <td>{label(p)}</td>
                  {data.roles.map((r) => {
                    const on = (current[r.role] ?? []).includes(p);
                    const cannotGrant = !on && !data.grantable.includes(p);
                    return (
                      <td key={r.role} className={r.editable ? undefined : 'col-locked'}>
                        {editable ? (
                          <input type="checkbox" checked={on} disabled={!r.editable || cannotGrant || busy}
                            title={!r.editable ? 'Locked: not below your role' : cannotGrant ? 'Your role does not have this permission' : undefined}
                            aria-label={`${r.label}: ${label(p)}`} onChange={(e) => toggle(r.role, p, e.target.checked)} />
                        ) : on ? '✓' : ''}
                      </td>
                    );
                  })}
                </tr>
                )),
              ])}
            </tbody>
          </table>
        </div>
      )}
      {editable && (
        <div className="row-end">
          <button type="button" className="btn btn-secondary btn-sm" disabled={!dirty || busy} onClick={() => { setDraft(null); setNote(null); }}>Discard</button>
          <button type="button" className="btn btn-primary btn-sm" ref={saveBtn} disabled={!dirty || busy} onClick={() => setConfirming(true)}>{busy ? 'Saving...' : 'Save'}</button>
        </div>
      )}
      {confirming && (
        <Modal labelledBy="perm-confirm-title" onClose={() => setConfirming(false)} returnFocus={saveBtn}>
          <h2 id="perm-confirm-title">Save permission changes?</h2>
          <p className="muted small">These apply to everyone with that role right away.</p>
          <ul>
            {changes.map((c) => <li key={c}>{c}</li>)}
          </ul>
          <div className="modal-actions">
            <button type="button" className="btn btn-secondary" onClick={() => setConfirming(false)}>Cancel</button>
            <button type="button" className="btn btn-primary" onClick={() => void save()}>Confirm</button>
          </div>
        </Modal>
      )}
    </section>
  );
}

// Roles (Nov 3): predefined roles (Agent, Manager, Admin, Super Admin, Finance, Senior developer). Only a
// Super Admin adds or deletes roles (15 Nov), ticking on a checklist exactly what the new role can do and
// see. "Gets tickets" means the role is auto-assigned tickets.
function RolesCard({ version, onChange }: { version: number; onChange: () => void }) {
  const { staff: me } = useSession();
  const m = useApi(() => request<RolePermissionsMatrix>('staff', 'GET', '/staff/role-permissions'), [version]);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const data = m.data;
  if (!data || !data.can_edit) return null;
  const isSuper = me?.role === data.locked_role;
  async function call(fn: () => Promise<unknown>, ok: string) {
    setBusy(true); setError(null); setNote(null);
    try { await fn(); setNote(ok); onChange(); return true; } catch (e) { setError(errText(e)); return false; } finally { setBusy(false); }
  }
  return (
    <>
      <section className="card">
        <h3>Roles</h3>
        <p className="muted small">Give people a predefined role instead of ticking boxes per person.{isSuper ? ' Add a new role below.' : ' Only a Super Admin can add or delete roles.'}</p>
        {error && <p className="error" role="alert">{error}</p>}
        {note && <p className="muted" role="status">{note}</p>}
        <div className="table-wrap">
          <table className="ticket-table roles-table">
            <thead><tr><th>Role</th><th>What it is for</th><th>People</th>{isSuper && <th><span className="sr-only">Actions</span></th>}</tr></thead>
            <tbody>
              {data.roles.map((r) => (
                <tr key={r.role} className={r.editable ? undefined : 'row-locked'}>
                  <td><strong>{r.label}</strong>{r.builtin ? <span className="muted small"> · built in</span> : null}</td>
                  <td className="small">{r.description || <span className="muted">-</span>}</td>
                  <td>{r.staff_count}</td>
                  {isSuper && <td>{!r.builtin && r.staff_count === 0 && (
                    <button type="button" className="btn btn-secondary btn-sm" disabled={busy}
                      onClick={() => void call(() => request('staff', 'DELETE', `/admin/roles/${r.role}`), `Deleted the role ${r.label}.`)}>Delete</button>
                  )}</td>}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
      {isSuper && (
        <NewRoleCard data={data} busy={busy}
          onSave={(body) => call(() => request('staff', 'POST', '/admin/roles', body), `Added the role ${body.label}. You can now give it to people above.`)} />
      )}
    </>
  );
}

interface NewRoleBody { label: string; description: string; rank: number; handles_tickets: boolean; permissions: Permission[] }

const LEVELS = [
  { rank: 10, label: 'Agent level' },
  { rank: 20, label: 'Manager level' },
  { rank: 30, label: 'Admin level' },
];

// Super Admin: add a role, with the checklist of everything a role can do and see.
function NewRoleCard({ data, busy, onSave }: { data: RolePermissionsMatrix; busy: boolean; onSave: (body: NewRoleBody) => Promise<boolean> }) {
  const [label, setLabel] = useState('');
  const [description, setDescription] = useState('');
  const [level, setLevel] = useState(20);
  const [tickets, setTickets] = useState(false);
  const [ticked, setTicked] = useState<Set<Permission>>(() => new Set(['viewTickets']));
  const info = data.permission_info;
  const groups = [...new Set(info.map((x) => x.group))];
  function toggle(p: Permission, on: boolean) {
    const next = new Set(ticked);
    if (on) next.add(p); else next.delete(p);
    setTicked(next);
  }
  function copyFrom(role: string) {
    const r = data.roles.find((x) => x.role === role);
    if (r) setTicked(new Set(r.permissions));
  }
  async function submit(e: FormEvent) {
    e.preventDefault();
    const ok = await onSave({ label: label.trim(), description: description.trim(), rank: level, handles_tickets: tickets,
      permissions: info.map((x) => x.key).filter((p) => ticked.has(p)) });
    if (ok) { setLabel(''); setDescription(''); setLevel(20); setTickets(false); setTicked(new Set(['viewTickets'])); }
  }
  return (
    <section className="card">
      <h3>Add a role</h3>
      <p className="muted small">Name the role and tick what people with it can do and see. You can change the ticks later in the table below.</p>
      <form onSubmit={(e) => void submit(e)} className="new-role-form">
        <div className="staff-form">
          <label className="field"><span className="field-label">Role name</span>
            <input value={label} onChange={(e) => setLabel(e.target.value)} placeholder="e.g. Support lead" required minLength={2} maxLength={60} /></label>
          <label className="field"><span className="field-label">What it is for</span>
            <input value={description} onChange={(e) => setDescription(e.target.value)} maxLength={300} /></label>
          <label className="field"><span className="field-label">Level</span>
            <select value={level} onChange={(e) => setLevel(Number(e.target.value))}>
              {LEVELS.map((l) => <option key={l.rank} value={l.rank}>{l.label}</option>)}
            </select>
          </label>
        </div>
        <label className="checkbox"><input type="checkbox" checked={tickets} onChange={(e) => setTickets(e.target.checked)} /> Gets tickets (auto-assigned)</label>
        <div className="new-role-tools">
          <span className="field-label">What this role can do</span>
          <select defaultValue="" aria-label="Copy the ticks from a role" onChange={(e) => { copyFrom(e.target.value); e.target.value = ''; }}>
            <option value="" disabled>Copy ticks from a role...</option>
            {data.roles.map((r) => <option key={r.role} value={r.role}>{r.label}</option>)}
          </select>
          <button type="button" className="btn btn-secondary btn-sm" onClick={() => setTicked(new Set(info.map((x) => x.key)))}>Tick all</button>
          <button type="button" className="btn btn-secondary btn-sm" onClick={() => setTicked(new Set())}>Clear</button>
        </div>
        <div className="perm-checklist">
          {groups.map((g) => (
            <fieldset key={g}>
              <legend>{g}</legend>
              {info.filter((x) => x.group === g).map((x) => (
                <label key={x.key} className="checkbox">
                  <input type="checkbox" checked={ticked.has(x.key)} onChange={(e) => toggle(x.key, e.target.checked)} />
                  {x.label}
                </label>
              ))}
            </fieldset>
          ))}
        </div>
        <div className="row-end">
          <span className="muted small">{ticked.size} of {info.length} ticked</span>
          <button type="submit" className="btn btn-primary" disabled={busy || label.trim().length < 2}>{busy ? 'Adding...' : 'Add role'}</button>
        </div>
      </form>
    </section>
  );
}
