import { useState } from 'react';
import { monthLabel } from '../chartFormat';

/** One series of monthly amounts as columns. Hover or focus a column for its exact value. */
export type MonthlyPoint = { month: string; value: number };

const WIDTH = 720;
const HEIGHT = 220;
const PAD = { top: 16, right: 12, bottom: 28, left: 56 };
const BAR_MAX = 24;
function niceMax(value: number) {
  if (value <= 0) return 1;
  const power = 10 ** Math.floor(Math.log10(value));
  for (const step of [1, 2, 2.5, 5, 10]) {
    if (value <= step * power) return step * power;
  }
  return 10 * power;
}

function compact(value: number) {
  if (value >= 10_000_000) return `${+(value / 10_000_000).toFixed(1)}Cr`;
  if (value >= 100_000) return `${+(value / 100_000).toFixed(1)}L`;
  if (value >= 10_000) return `${+(value / 1000).toFixed(0)}K`;
  return value.toLocaleString('en-IN');
}

export default function MonthlyBars({
  points,
  format,
  label,
}: {
  points: MonthlyPoint[];
  format: (value: number) => string;
  label: string;
}) {
  const [active, setActive] = useState<number | null>(null);
  const max = niceMax(Math.max(0, ...points.map((p) => p.value)));
  const plotW = WIDTH - PAD.left - PAD.right;
  const plotH = HEIGHT - PAD.top - PAD.bottom;
  const band = plotW / Math.max(points.length, 1);
  const barW = Math.min(BAR_MAX, band - 6);
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((t) => t * max);
  const y = (v: number) => PAD.top + plotH - (v / max) * plotH;
  const last = points.length - 1;

  return (
    <div className="monthly-bars">
      <svg viewBox={`0 0 ${WIDTH} ${HEIGHT}`} role="img" aria-label={label}>
        {ticks.map((t) => (
          <g key={t}>
            <line className="chart-grid" x1={PAD.left} x2={WIDTH - PAD.right} y1={y(t)} y2={y(t)} />
            <text className="chart-axis" x={PAD.left - 8} y={y(t) + 4} textAnchor="end">
              {compact(t)}
            </text>
          </g>
        ))}
        {points.map((p, i) => {
          const cx = PAD.left + band * i + band / 2;
          const h = Math.max(0, (p.value / max) * plotH);
          const top = PAD.top + plotH - h;
          const r = Math.min(4, h, barW / 2);
          // Rounded data end, square at the baseline.
          const d =
            h > 0
              ? `M${cx - barW / 2},${PAD.top + plotH} V${top + r} Q${cx - barW / 2},${top} ${cx - barW / 2 + r},${top} H${
                  cx + barW / 2 - r
                } Q${cx + barW / 2},${top} ${cx + barW / 2},${top + r} V${PAD.top + plotH} Z`
              : '';
          return (
            <g
              key={p.month}
              tabIndex={0}
              aria-label={`${monthLabel(p.month)}: ${format(p.value)}`}
              onMouseEnter={() => setActive(i)}
              onMouseLeave={() => setActive(null)}
              onFocus={() => setActive(i)}
              onBlur={() => setActive(null)}
            >
              {/* Hit target: the whole band, taller than the bar. */}
              <rect x={cx - band / 2} y={PAD.top} width={band} height={plotH} fill="transparent" />
              {d ? <path d={d} className={`chart-bar${active === i ? ' is-active' : ''}`} /> : null}
              <text className="chart-axis" x={cx} y={HEIGHT - 8} textAnchor="middle">
                {monthLabel(p.month)}
              </text>
              {i === last && p.value > 0 ? (
                <text className="chart-value" x={cx} y={top - 6} textAnchor="middle">
                  {compact(p.value)}
                </text>
              ) : null}
            </g>
          );
        })}
        <line className="chart-baseline" x1={PAD.left} x2={WIDTH - PAD.right} y1={y(0)} y2={y(0)} />
      </svg>
      {active !== null && points[active] ? (
        <div
          className="chart-tooltip"
          style={{ left: `${((PAD.left + band * active + band / 2) / WIDTH) * 100}%` }}
          role="status"
        >
          <strong>{monthLabel(points[active].month)}</strong>
          <span>{format(points[active].value)}</span>
        </div>
      ) : null}
    </div>
  );
}
