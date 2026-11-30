export type Status =
  | 'open' | 'in_progress' | 'waiting_on_user'
  // Approval flow (Nov 3): asked a manager, their answer, the approved change was carried out.
  | 'request_sent' | 'accepted' | 'declined' | 'completed'
  | 'resolved';
// A ticket category key. Categories live in the backend (Categories page), so this is any string.
export type Topic = string;
// Roles and permissions come from the backend (roles table, permissions.PERMISSIONS), so admins can add
// roles and developers can add permissions without touching these types.
export type Role = string;
export type Permission = string;

export const STATUSES: Record<Status, string> = {
  open: 'Open',
  in_progress: 'In progress',
  waiting_on_user: 'Waiting on user',
  request_sent: 'Request sent',
  accepted: 'Request approved',
  declined: 'Request rejected',
  completed: 'Completed',
  resolved: 'Resolved',
};
// The statuses staff pick by hand; the others are set by the approval flow.
export const MANUAL_STATUSES: Status[] = ['open', 'in_progress', 'waiting_on_user', 'resolved'];
export const APPROVAL_STATUSES: Status[] = ['request_sent', 'accepted', 'declined', 'completed'];

// Category labels by key. Starts with the seeded list so screens never wait for it; the Ops nav
// replaces it with the live list from /staff/categories (loadTopicLabels). Unknown keys show the key.
const topicLabels: Record<string, string> = {
  billing: 'Charge, refund or invoice',
  billing_plan: 'Plan or subscription',
  account_login: "Can't log in or reset my password",
  verification: 'ID or student verification failing',
  tech_page_error: 'Page not loading or showing an error',
  tech_notifications: 'Emails or notifications not arriving',
  other: 'Other technical issue',
  voush_requests: 'Voush requests',
  sharing_reports: 'Sharing and reports',
  feedback_suggestion: 'Suggestion or feature request',
  feedback_unhappy: 'Unhappy with an outcome',
  referrals: 'Referral program',
};
export const TOPICS: Record<Topic, string> = new Proxy(topicLabels, {
  get: (t, k) => (typeof k === 'string' ? t[k] ?? k : undefined),
});
export function setTopicLabels(list: { key: string; label: string }[]) {
  for (const k of Object.keys(topicLabels)) delete topicLabels[k];
  for (const c of list) topicLabels[c.key] = c.label;
}

// A category as staff see it (Categories page).
export interface Category {
  key: string;
  label: string;
  description: string;
  group_label: string;
  sort_order: number;
  is_active: boolean;
  visible_plans: ('basic' | 'pro' | 'premium' | 'student')[];
  updated_at: string;
  ticket_count: number;
  open_count: number;
}

// A category as a customer sees it (Contact support form); hidden ones are left out.
export interface CustomerTopic {
  value: string;
  label: string;
  description: string;
  group: string;
}

export interface StaffMe {
  id: number;
  email: string;
  name: string;
  role: Role;
  role_label: string;
  permissions: Permission[];
  // The role gets tickets assigned automatically.
  handles_tickets?: boolean;
  // The role can access resolved tickets.
  can_view_resolved?: boolean;
}

export interface CustomerMe {
  user_id: string;
  email: string;
  name: string;
}

export interface Ticket {
  id: number;
  reference: string;
  topic: Topic;
  topic_label: string;
  subject: string;
  description: string;
  status: Status;
  status_label: string;
  reopen_count: number;
  reopen_label: string | null;
  created_at: string;
  updated_at: string;
  resolved_at: string | null;
  voush_topic: boolean;
  // Customer's thumbs up/down after it was resolved (cleared when reopened).
  rating?: 'up' | 'down' | null;
  rating_comment?: string | null;
  rated_at?: string | null;
  // staff only
  customer_user_id?: string;
  customer_email?: string;
  customer_name?: string;
  owner_id?: number | null;
  owner_name?: string | null;
  // Reda's reopen rule: a customer reopen sends the ticket back to the queue for someone new
  // (previous_owners cannot take it again); the 3rd reopen escalates it to a manager.
  escalated?: boolean;
  escalated_at?: string | null;
  previous_owners?: string[];
  // 'customer' or 'reported_voush' (made automatically from a reported voush)
  source?: string;
}

export interface TimelineMessage {
  type: 'message';
  id: number;
  author_type: 'user' | 'ops';
  author: string;
  visibility: 'public' | 'internal';
  via: 'web' | 'email';
  body: string;
  created_at: string;
}

export interface TimelineEvent {
  type: 'event';
  id: number;
  kind: string;
  old_value: string | null;
  new_value: string | null;
  actor: string;
  created_at: string;
}

export type TimelineItem = TimelineMessage | TimelineEvent;

export interface Attachment {
  id: number;
  filename: string;
  content_type: string;
  size_bytes: number;
  created_at: string;
}

export interface Access {
  mode: 'act' | 'take' | 'view';
  message: string | null;
  can_reply: boolean;
  can_resolve: boolean;
  can_assign: boolean;
  can_take: boolean;
  can_reopen?: boolean;
  can_approve?: boolean;
  can_request_consent: boolean;
}

// A sensitive fix tool (refund, plan change, suspend) an agent asked a manager to approve.
export interface ActionRequest {
  id: number;
  ticket_reference: string;
  ticket_subject: string;
  customer_name: string;
  customer_email: string;
  customer_user_id: string;
  tool: string;
  tool_label: string;
  values: Record<string, string>;
  reason: string;
  status: 'pending' | 'approved' | 'declined' | 'completed' | 'cancelled' | 'expired';
  requested_by: string;
  requested_by_id: number;
  created_at: string;
  decided_by: string | null;
  decision_note: string | null;
  decided_at: string | null;
  completed_by: string | null;
  result: string | null;
  completed_at: string | null;
}

export type ConsentStatus = 'pending' | 'granted' | 'declined' | 'expired';

export interface Consent {
  status: ConsentStatus;
  requested_at?: string;
  checked_at?: string;
}

// One stretch of ownership. until = null means they have it now. how: 'auto', 'took it',
// or 'assigned by <name>'. ended: 'reopened' (customer reopened it), 'reassigned', or null.
export interface AssignmentStint {
  owner: string;
  since: string;
  until: string | null;
  how: string;
  ended: 'reopened' | 'reassigned' | null;
}

export interface StaffTicketDetail extends Ticket {
  assignment_history?: AssignmentStint[];
  approval?: ActionRequest | null;
  timeline: TimelineItem[];
  attachments: Attachment[];
  access: Access;
  consent: Consent | null;
}

export interface CustomerTicketDetail extends Ticket {
  timeline: TimelineMessage[];
  attachments: Attachment[];
}

export interface TicketList {
  items: Ticket[];
  total: number;
  limit: number;
  offset: number;
  counts: Record<Status, number>;
  reported_sync_error?: string | null;
}

export interface StaffMember {
  id: number;
  email: string;
  name: string;
  role: Role;
  role_label: string;
  is_active: boolean;
  created_at: string;
  can_manage?: boolean;
}

export interface PermissionInfo {
  key: Permission;
  label: string;
  group: string;
}

export interface RolePermissionsMatrix {
  permissions: Permission[];
  permission_info: PermissionInfo[];
  locked_role: Role;
  can_edit: boolean;
  grantable: Permission[];
  rank: number;
  roles: (RoleInfo & { locked: boolean; editable: boolean; staff_count: number })[];
}

export interface RoleInfo {
  role: Role;
  label: string;
  description: string;
  rank: number;
  handles_tickets: boolean;
  builtin: boolean;
  permissions: Permission[];
}

// Admin Home company report (/staff/business/summary).
export interface BusinessKpi { key: string; label: string; value: number; previous: number; change_pct: number | null }
export interface BusinessDay {
  date: string; active_users: number; new_signups: number; paying_users: number; mrr: number; visits: number;
  by_plan: Record<string, number>; visits_by_type: Record<string, number>; vouch_requests: Record<string, number>;
  tickets_created: number; tickets_resolved: number;
}
export interface BusinessReport {
  period: string; period_label: string; date_from: string; date_to: string;
  previous: { date_from: string; date_to: string };
  currency: string; plan_prices: Record<string, number>;
  kpis: BusinessKpi[]; by_plan: Record<string, number>; paid_share_pct: number;
  visits_by_type: Record<string, number>; vouch_requests: Record<string, number>;
  tickets: { created: number; resolved: number };
  daily: BusinessDay[];
  source: 'mock' | 'voushify';
}

export interface VoushReport {
  reason: string | null;
  reported_at?: string | null;
  reporter?: string | null;
}

export interface Voush {
  id: string;
  type: string;
  reported: boolean;
  reports?: VoushReport[];
  report_reason: string | null;
  created_at: string | null;
  text_visible: boolean;
  text: string | null;
  author_name: string | null;
  hidden_reason: string | null;
  attachments: VoushAttachment[];
}

export interface VoushAttachment {
  id: string;
  kind: 'document' | 'video';
  file_name: string;
  content_type: string;
  size_bytes: number | null;
}

export interface VoushPanel {
  voush_content: boolean;
  message?: string;
  consent: Consent | null;
  items: Voush[];
  can_request_consent: boolean;
}

export interface ReportedVoush {
  id: string;
  text: string;
  author_name: string | null;
  reports?: VoushReport[];
  report_reason: string | null;
  reported_at: string | null;
  voushee_id: string;
  voushee_name: string | null;
  voushee_email: string | null;
}

export interface Paged<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}

export interface CustomerProfile {
  id: string | number;
  email: string;
  name: string;
  handle?: string;
  plan?: string;
  account_status?: string;
  verified?: boolean;
  email_verified?: boolean;
  phone_verified?: boolean;
  id_verified?: boolean;
  joined_at?: string;
  voush_counts?: { public: number; network: number; restricted: number; total: number };
}

export interface CustomerListItem extends CustomerProfile {
  ticket_counts: { total: number; open: number };
}

export interface CustomerDetail {
  profile: CustomerProfile;
  tickets: Ticket[];
}

export interface Overview {
  by_status: Record<Status, number>;
  by_topic: Record<Topic, number>;
  owners: { id: number; name: string; role: Role; open_count: number; waiting_count: number }[];
  owner_status: {
  owner_id: number | null;
  owner_name: string;
  status: Status;
  n: number;
}[];
period_metrics: {
  unresolved: number;
  resolved: number;
  in_progress: number;
  waiting: number;
  reopened: number;
  ever_resolved: number;
  avg_resolve_hours: number | null;
};

period_by_topic: Record<string, number>;
  unassigned: number;
  reopened: number;
  total: number;
  created_7d: number;
  resolved_7d: number;
  avg_resolve_hours: number | null;
  total_month: number;
  /** Same number as total_month: tickets created in the selected period. */
  period_total?: number;
  open: number;
  waiting: number;
  resolved_month: number;
  /** Same number as resolved_month: tickets resolved in the selected period. */
  period_resolved?: number;
  report_timezone?: string;
  ever_resolved: number;
  oldest_open: { reference: string; topic: Topic; created_at: string } | null;
  needs_attention: {
    reference: string; subject: string; topic: Topic; status: Status; owner_id: number | null; owner_name: string | null;
    created_at: string; updated_at: string; reason: 'unassigned' | 'waiting' | 'old';
  }[];
  resolved_by: { id: number; name: string; role: Role; resolved_all: number; resolved_month: number; avg_resolve_hours: number | null }[];
}
