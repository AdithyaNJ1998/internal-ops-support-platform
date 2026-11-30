import type { Status } from '../types';
import { STATUSES } from '../types';

const statusClass: Record<Status, string> = {
  open: 'pill--new',
  in_progress: 'pill--progress',
  waiting_on_user: 'pill--waiting',
  request_sent: 'pill--medium',
  accepted: 'pill--progress',
  declined: 'pill--urgent',
  completed: 'pill--low',
  resolved: 'pill--resolved',
};

export function StatusPill({ status }: { status: Status }) {
  return <span className={`pill ${statusClass[status]}`}>{STATUSES[status]}</span>;
}

export function TopicPill({ label }: { label: string }) {
  return <span className="pill pill--plan">{label}</span>;
}

// Reopened 3 times: only a manager (someone who can assign) may own it now.
export function EscalatedPill({ show }: { show?: boolean }) {
  if (!show) return null;
  return <span className="pill pill--urgent" title="Reopened 3 times. A manager handles it now.">Escalated</span>;
}

// Reopen count is shown in words: once, twice, more than twice.
export function ReopenPill({ label }: { label: string | null }) {
  if (!label) return null;
  return <span className="pill pill--high">{label}</span>;
}

// Made automatically from a reported voush (Nov 3: reported voushes are tickets, not a separate tab).
export function SourcePill({ source }: { source?: string }) {
  if (source !== 'reported_voush') return null;
  return <span className="pill pill--plan" title="Created automatically from a reported voush">Auto: reported voush</span>;
}
