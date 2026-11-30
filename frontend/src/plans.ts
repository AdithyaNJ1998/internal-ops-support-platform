// Plans a customer profile can be on (Reda, Nov): basic, pro, premium and student only.
// `free` is gone from the product: records that still carry it are shown as "no plan" until
// Voushify migrates them.
export type PlanKey = 'basic' | 'pro' | 'premium' | 'student';

export const PLANS: PlanKey[] = ['basic', 'pro', 'premium', 'student'];

export const PLAN_LABELS: Record<PlanKey, string> = {
  basic: 'Basic',
  pro: 'Pro',
  premium: 'Premium',
  student: 'Student',
};

const KNOWN = new Set<string>(PLANS);

export function isKnownPlan(plan: string | null | undefined): plan is PlanKey {
  return !!plan && KNOWN.has(plan.toLowerCase());
}

// Display helper: "pro" -> "Pro", "free" -> "-" (no plan any more), anything else capitalised.
export function planLabel(plan: string | null | undefined): string {
  if (!plan) return '-';
  const key = plan.toLowerCase();
  if (key === 'free') return '-';
  if (isKnownPlan(key)) return PLAN_LABELS[key as PlanKey];
  return plan.charAt(0).toUpperCase() + plan.slice(1);
}
