interface Segment {
  value: number;
  color: string;
}

// Ring chart with the total in the middle, used on the ticket overview cards.
export default function Donut({ segments, total }: { segments: Segment[]; total: number }) {
  const r = 38;
  const c = 2 * Math.PI * r;
  const sum = segments.reduce((a, s) => a + s.value, 0);
  let offset = 0;
  return (
    <svg className="donut" viewBox="0 0 100 100" role="img" aria-label={`${total}`}>
      <circle cx="50" cy="50" r={r} fill="none" stroke="var(--track)" strokeWidth="14" />
      {sum > 0 &&
        segments.map((s, i) => {
          const len = (s.value / sum) * c;
          const el = (
            <circle
              key={i}
              cx="50"
              cy="50"
              r={r}
              fill="none"
              stroke={s.color}
              strokeWidth="14"
              strokeDasharray={`${len} ${c - len}`}
              strokeDashoffset={-offset}
              transform="rotate(-90 50 50)"
            />
          );
          offset += len;
          return el;
        })}
      <text x="50" y="50" textAnchor="middle" dominantBaseline="central" className="donut-num">
        {total}
      </text>
    </svg>
  );
}
