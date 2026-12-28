import React from "react";

const RING = [
  "text-chart-1", "text-chart-2", "text-chart-3", "text-chart-4", "text-chart-5",
  "text-chart-6", "text-chart-7", "text-chart-8", "text-chart-9", "text-chart-10",
] as const;

/** The least a part takes of the ring, in percent. */
const LEAST = 0.8;

/**
 * A ring of shares, in the order and colours of the list beside it, which names them. With `onPick`
 * its parts can be pointed at and pressed; the list must do the same for the keyboard, as a sliver
 * is too small to be a button.
 */
export const ShareRing: React.FC<{
  label: string;
  parts: { label: string; pct: number }[];
  /** The part to bring out; the others fade. */
  active?: string | null;
  onPoint?: (label: string | null) => void;
  onPick?: (label: string) => void;
  className?: string;
  children: React.ReactNode;
}> = ({ label, parts, active = null, onPoint, onPick, className = "max-w-56", children }) => {
  let start = 0;
  // A tiny part is drawn wide enough to see and press, and the others give up that room.
  const widths = parts.map((part) => (part.pct > 0 ? Math.max(part.pct, LEAST) : 0));
  const fit = Math.min(1, 100 / Math.max(1, widths.reduce((sum, w) => sum + w, 0)));
  return (
    <div className={`relative mx-auto aspect-square w-full ${className}`}>
      <svg viewBox="0 0 100 100" className="size-full -rotate-90" role="img" aria-label={label} onPointerLeave={() => onPoint?.(null)}>
        {parts.map((part, i) => {
          const from = start;
          const width = widths[i] * fit;
          start += width;
          // A sliver of the card shows between two parts, narrower beside a tiny one.
          const drawn = width - Math.min(0.5, width / 4);
          return (
            <circle
              key={part.label}
              cx="50"
              cy="50"
              r="41"
              fill="none"
              stroke="currentColor"
              strokeWidth={active === part.label ? 17 : 15}
              pathLength="100"
              // A gap longer than the ring: one that only fills it can round short, and the part starts again.
              strokeDasharray={`${drawn} 200`}
              strokeDashoffset={-from}
              className={`${RING[i % RING.length]} ${onPick ? "cursor-pointer motion-safe:transition-opacity" : ""}`}
              opacity={active === null || active === part.label ? 1 : 0.35}
              // A tap also enters, and stays pointed at.
              onPointerEnter={() => onPoint?.(part.label)}
              onClick={() => onPick?.(part.label)}
            >
              {!onPick && <title>{`${part.label}: ${part.pct}%`}</title>}
            </circle>
          );
        })}
      </svg>
      <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center text-center">
        {children}
      </div>
    </div>
  );
};

/** The shape of a value over time, on a strong card. Its scale is its own, so it has no numbers. */
export const TrendLine: React.FC<{
  label: string;
  points: { as_of: string; value: string }[];
  /** What to say without a line. */
  none: string;
}> = ({ label, points, none }) => {
  if (points.length < 2) return <p className="h-9 text-xs text-brand-ink-muted">{none}</p>;
  const days = points.map((p) => Date.parse(p.as_of));
  const values = points.map((p) => Number(p.value));
  const low = Math.min(...values);
  const range = Math.max(...values) - low || 1;
  const span = days[days.length - 1] - days[0] || 1;
  const line = values
    .map((v, i) => `${(((days[i] - days[0]) / span) * 100).toFixed(2)},${(28 - ((v - low) / range) * 26).toFixed(2)}`)
    .join(" ");
  return (
    <svg
      viewBox="0 0 100 30"
      preserveAspectRatio="none"
      role="img"
      aria-label={label}
      className="block h-9 w-full text-brand-icon"
    >
      <polygon points={`0,30 ${line} 100,30`} fill="currentColor" opacity="0.18" />
      <polyline
        points={line}
        fill="none"
        stroke="currentColor"
        strokeWidth="1.75"
        strokeLinejoin="round"
        vectorEffect="non-scaling-stroke"
      />
    </svg>
  );
};

/** A thin bar for how much of the whole, or of the largest, a row is. */
export const ShareBar: React.FC<{ pct: number; className?: string }> = ({ pct, className = "bg-chart-main" }) => (
  <div aria-hidden className="h-1.5 overflow-hidden rounded-full bg-surface-track">
    <div className={`h-full rounded-full ${className}`} style={{ width: `${Math.max(0, Math.min(100, pct))}%` }} />
  </div>
);
