// Report days and displayed times use the backend's REPORT_TIMEZONE (default New York),
// not the browser's zone. loadPublicConfig() replaces this when /api/health answers.
let reportTz = 'America/New_York';

export function reportTimezone() {
  return reportTz;
}

export function setReportTimezone(tz: string) {
  if (tz) reportTz = tz;
}

export function labelize(value: string | null | undefined) {
  if (!value) return '';
  return value.replace(/[_-]+/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());
}

const ISO_STAMP = /\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})/g;

export function humanizeText(text: string) {
  return text.replace(ISO_STAMP, (stamp) => {
    const parsed = new Date(stamp);
    return Number.isNaN(parsed.getTime()) ? stamp : formatDateTime(stamp);
  });
}

/** Calendar date (YYYY-MM-DD) in the report time zone. */
export function zonedISO(date = new Date(), timeZone = reportTz) {
  return new Intl.DateTimeFormat('en-CA', { timeZone, year: 'numeric', month: '2-digit', day: '2-digit' }).format(date);
}

/** Noon UTC on today's calendar date in the report time zone, so day maths stay on that date. */
export function zonedToday() {
  const [year, month, day] = zonedISO().split('-').map(Number);
  return new Date(Date.UTC(year, month - 1, day, 12));
}

/** Readable duration: "10 min", "1 hr", "10.4 hrs", "1 day 19 hrs", "12 days 12 hrs". Under 24h stays min/hrs; 24h+ is whole days plus remaining hours, omitting hours when 0. */
export function formatDurationHours(hours: number | null | undefined) {
  if (hours == null || Number.isNaN(Number(hours))) return '-';
  const h = Math.max(0, Number(hours));
  const mins = Math.round(h * 60);
  if (mins < 60) return mins === 1 ? '1 min' : `${mins} min`;
  const hoursRounded = Math.round(h * 10) / 10;
  if (hoursRounded < 24) {
    if (hoursRounded === 1) return '1 hr';
    return Number.isInteger(hoursRounded) ? `${hoursRounded} hrs` : `${hoursRounded.toFixed(1)} hrs`;
  }
  let days = Math.floor(h / 24);
  let rem = Math.round(h - days * 24);
  if (rem === 24) {
    days += 1;
    rem = 0;
  }
  const dayPart = days === 1 ? '1 day' : `${days} days`;
  if (rem === 0) return dayPart;
  const hourPart = rem === 1 ? '1 hr' : `${rem} hrs`;
  return `${dayPart} ${hourPart}`;
}

export function age(iso: string, now = Date.now()) {
  return formatDurationHours((now - new Date(iso).getTime()) / 3600_000);
}

export function hoursSince(iso: string, now = Date.now()) {
  return (now - new Date(iso).getTime()) / 3600_000;
}

export function formatDateTime(iso: string) {
  return new Date(iso).toLocaleString('en-GB', {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    timeZone: reportTz,
  });
}

export function formatDate(iso: string) {
  return new Date(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: reportTz });
}

// Full date (Reda, Nov): a "Joined" column is ambiguous without the year, so show all of it.
export function formatFullDate(iso: string) {
  return new Date(iso).toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric', timeZone: reportTz });
}

export function initials(name: string) {
  return name
    .split(/\s+/)
    .map((p) => p[0])
    .join('')
    .slice(0, 2)
    .toUpperCase();
}

/** Hide the first conversation message when it repeats the ticket description. */
export function withoutOpeningCopy<T extends { type?: string; body?: string }>(description: string, timeline: T[]) {
  const desc = description.trim();
  const first = timeline.find((item) => item.type !== 'event');
  if (!first || (first.body ?? '').trim() !== desc) return timeline;
  return timeline.filter((item) => item !== first);
}
