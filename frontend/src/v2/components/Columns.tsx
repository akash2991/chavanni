import React from "react";
import "./columns.css";

export interface ColumnPart {
  id: string;
  name: string;
  /** Its share of the whole; null when it isn't known. */
  pct: number | null;
  amount: React.ReactNode;
  /** Any CSS colour. */
  colour: string;
}

/** More than these lie down as rows where there is little width. */
const FEW = 3;

export const shareText = (pct: number | null): string =>
  pct === null ? "—" : pct > 0 && pct < 0.1 ? "<0.1%" : `${pct.toFixed(1)}%`;

/**
 * A whole in a few wide columns, the tallest being the largest share. Each is a button that chooses
 * its part, and pressed again gives up the choice.
 */
export const Columns: React.FC<{
  /** What pressing one does, for a screen reader. */
  label: string;
  parts: ColumnPart[];
  chosen: string | null;
  onChoose: (id: string | null) => void;
}> = ({ label, parts, chosen, onChoose }) => {
  const largest = Math.max(0, ...parts.map((p) => p.pct ?? 0));
  return (
    <div className="v2-columns-frame">
      <div role="group" aria-label={label} className="v2-columns" data-few={parts.length <= FEW || undefined}>
        {parts.map((part) => (
          <button
            key={part.id}
            type="button"
            aria-pressed={chosen === part.id}
            data-faded={(chosen !== null && chosen !== part.id) || undefined}
            className="v2-column motion-colors rounded-card"
            style={{ "--part": part.colour, "--size": largest > 0 ? (part.pct ?? 0) / largest : 0 } as React.CSSProperties}
            onClick={() => onChoose(chosen === part.id ? null : part.id)}
          >
            <span className="v2-column-name text-sm text-ink-muted">
              {part.name} <span className="whitespace-nowrap tabular-nums">{shareText(part.pct)}</span>
            </span>{" "}
            <span className="v2-column-amount text-lg font-semibold tabular-nums">{part.amount}</span>
            <span aria-hidden className="v2-column-bar motion-fade">
              <span className="v2-column-dot" />
            </span>
          </button>
        ))}
      </div>
    </div>
  );
};
