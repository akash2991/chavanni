import React from "react";
import type { components } from "../../../api/schema";
import { cx, Tooltip } from "../../../components/ui";
import { ShortMoney } from "../money/ShortMoney";

export type Confidence = components["schemas"]["ConfidencePayload"];
type Level = components["schemas"]["LevelPayload"];

export interface Choice {
  area: string;
  level: number;
}

/** One colour, fading as less is known. The number on it says the same to who can't tell them apart. */
const STRENGTH: Record<number, number> = { 5: 100, 4: 70, 3: 44, 2: 22, 1: 6 };
const fill = (level: number) =>
  `color-mix(in oklab, var(--cv-accent) ${STRENGTH[level]}%, var(--cv-surface-raised))`;

const Number: React.FC<{ level: number }> = ({ level }) => (
  <span className="grid size-4 place-items-center rounded-full bg-surface-raised text-xs leading-none font-semibold text-ink">
    {level}
  </span>
);

export const Legend: React.FC<{ levels: Level[] }> = ({ levels }) => (
  <ul aria-label="Levels" className="flex flex-wrap gap-x-4 gap-y-1 text-sm">
    {levels.map((l) => (
      <li key={l.level} className="flex items-center gap-1.5">
        <span className="grid h-5 w-7 place-items-center rounded-item border border-ink-muted" style={{ background: fill(l.level) }}>
          <Number level={l.level} />
        </span>
        <Tooltip content={l.meaning}>
          <button type="button" className="min-h-6 border-b border-dotted border-ink-muted">{l.name}</button>
        </Tooltip>
      </li>
    ))}
  </ul>
);

const items = (n: number) => `${n.toLocaleString("en-IN")} ${n === 1 ? "item" : "items"}`;

/** Each area's money, split by how sure it is. Pressing a part lists what is in it. */
export const LevelBars: React.FC<{
  areas: Confidence["areas"];
  chosen: Choice | null;
  onChoose: (choice: Choice | null) => void;
  privacy: boolean;
}> = ({ areas, chosen, onChoose, privacy }) => (
  <ul aria-label="How sure each area is" className="space-y-3">
    {areas.map(({ area, name, tally }) => {
      const total = tally.levels.reduce((sum, l) => sum + parseFloat(l.amount), 0);
      // Something without an amount has no width of its own, but still has to be found.
      const parts = tally.levels.filter((l) => l.count > 0);
      return (
        <li key={area} className="grid items-center gap-x-3 gap-y-1 sm:grid-cols-[12rem_minmax(0,1fr)_5rem]">
          <span className="font-semibold">{name}</span>
          <div role="group" aria-label={name} className="order-last flex h-8 gap-0.5 sm:order-none">
            {parts.map((l) => {
              const on = chosen?.area === area && chosen.level === l.level;
              return (
                <button
                  key={l.level}
                  type="button"
                  aria-pressed={on}
                  aria-label={`${name}: ${l.level} ${l.name}, ${items(l.count)}`}
                  onClick={() => onChoose(on ? null : { area, level: l.level })}
                  className={cx(
                    "grid min-w-6 place-items-center rounded-item border border-ink-muted hover:brightness-95",
                    on && "outline-2 outline-offset-2 outline-ink"
                  )}
                  style={{ background: fill(l.level), flex: `${total > 0 ? parseFloat(l.amount) / total : 1} 1 0` }}
                >
                  <Number level={l.level} />
                </button>
              );
            })}
          </div>
          <span className="text-sm text-ink-muted tabular-nums sm:text-right">
            <ShortMoney value={tally.amount} privacy={privacy} />
          </span>
        </li>
      );
    })}
  </ul>
);
