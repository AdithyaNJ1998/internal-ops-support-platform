import { describe, expect, it } from 'vitest';
import { formatDate, formatDurationHours, setReportTimezone, withoutOpeningCopy } from './format';

describe('formatDurationHours', () => {
  it('formats minutes, hours and days with singular labels', () => {
    expect(formatDurationHours(null)).toBe('-');
    expect(formatDurationHours(undefined)).toBe('-');
    expect(formatDurationHours(0)).toBe('0 min');
    expect(formatDurationHours(1 / 60)).toBe('1 min');
    expect(formatDurationHours(10 / 60)).toBe('10 min');
    expect(formatDurationHours(59 / 60)).toBe('59 min');
    expect(formatDurationHours(1)).toBe('1 hr');
    expect(formatDurationHours(1.04)).toBe('1 hr');
    expect(formatDurationHours(10)).toBe('10 hrs');
    expect(formatDurationHours(10.4)).toBe('10.4 hrs');
    expect(formatDurationHours(23.9)).toBe('23.9 hrs');
    expect(formatDurationHours(24)).toBe('1 day');
    expect(formatDurationHours(25)).toBe('1 day 1 hr');
    expect(formatDurationHours(25.6)).toBe('1 day 2 hrs');
    expect(formatDurationHours(43.2)).toBe('1 day 19 hrs');
    expect(formatDurationHours(47.9)).toBe('2 days');
    expect(formatDurationHours(48)).toBe('2 days');
    expect(formatDurationHours(49)).toBe('2 days 1 hr');
    expect(formatDurationHours(288)).toBe('12 days');
    expect(formatDurationHours(300)).toBe('12 days 12 hrs');
    expect(formatDurationHours(-3)).toBe('0 min');
  });
});

describe('formatDate', () => {
  it('includes the year', () => {
    setReportTimezone('America/New_York');
    expect(formatDate('2026-11-25T00:21:43.478637+00:00')).toMatch(/2026/);
  });
});

describe('withoutOpeningCopy', () => {
  const desc = 'I see two charges for my Basic plan.';
  const opening = { type: 'message' as const, body: desc };
  const reply = { type: 'message' as const, body: 'We refunded the duplicate charge.' };
  const created = { type: 'event' as const, body: undefined };

  it('hides the first message when it repeats the description', () => {
    expect(withoutOpeningCopy(desc, [created, opening, reply])).toEqual([created, reply]);
  });

  it('keeps later messages that happen to match the description', () => {
    const later = { type: 'message' as const, body: desc };
    expect(withoutOpeningCopy(desc, [created, opening, later])).toEqual([created, later]);
  });

  it('keeps the first message when the text differs', () => {
    const other = { type: 'message' as const, body: 'Something else' };
    expect(withoutOpeningCopy(desc, [created, other, reply])).toEqual([created, other, reply]);
  });
});
