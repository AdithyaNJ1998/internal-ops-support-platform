import { describe, expect, it } from 'vitest';
import { planLabel } from './plans';

describe('planLabel', () => {
  it('maps free to Basic Plan and keeps named plans', () => {
    expect(planLabel('free')).toBe('Basic Plan');
    expect(planLabel('FREE')).toBe('Basic Plan');
    expect(planLabel('basic')).toBe('Basic');
    expect(planLabel('pro')).toBe('Pro');
    expect(planLabel('premium')).toBe('Premium');
    expect(planLabel('student')).toBe('Student');
    expect(planLabel(null)).toBe('-');
    expect(planLabel(undefined)).toBe('-');
    expect(planLabel('enterprise')).toBe('Enterprise');
  });
});
