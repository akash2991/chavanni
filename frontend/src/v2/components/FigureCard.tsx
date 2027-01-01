import React, { useState } from "react";
import { Button, Card } from "../../components/ui";
import "./figureCard.css";

/**
 * One figure as a card. `strong` puts the name and figure on the theme's dark panel, for the few
 * cards that matter most on a screen. Badges and gains go in `children`, on the plain part, where
 * their colours can be read.
 */
export const FigureCard: React.FC<{
  label: string;
  /** What to show in place of `label`, such as a link. `label` still names the card. */
  title?: React.ReactNode;
  tip?: React.ReactNode;
  action?: React.ReactNode;
  /** The panel's date range, at the end of its header. */
  control?: React.ReactNode;
  figure?: React.ReactNode;
  strong?: boolean;
  /** A small drawing under the figure of a strong card. */
  drawing?: React.ReactNode;
  footer?: React.ReactNode;
  className?: string;
  children?: React.ReactNode;
}> = ({ label, title, tip, action, control, figure, strong = false, drawing, footer, className = "", children }) => {
  const head = (
    <div className={`flex flex-wrap items-center justify-between gap-x-2 text-sm ${strong ? "" : "min-h-7 text-ink-muted"}`}>
      <span className="flex min-w-0 flex-wrap items-center gap-x-2">
        <span className="flex min-w-0 items-center gap-1 font-semibold">
          {title ?? label}
          {tip}
        </span>
        {action}
      </span>
      {control && <span className="flex min-w-0 max-w-full">{control}</span>}
    </div>
  );
  return (
    <Card role="group" aria-label={label} className={`v2-card min-w-0 overflow-hidden ${className}`}>
      <div className="flex h-full flex-col">
        {strong && (
          <div className="v2-card-top space-y-1 p-3 sm:p-4">
            {head}
            {figure}
            {drawing}
          </div>
        )}
        <div className={`flex-1 space-y-1 p-3 ${strong ? "sm:px-4" : ""}`}>
          {!strong && head}
          {!strong && figure}
          {children}
        </div>
        {footer && <div className="border-t border-rule px-3 py-1 text-center">{footer}</div>}
      </div>
    </Card>
  );
};

/** A card's figure, where it isn't `strong`. */
export const Figure: React.FC<{ children: React.ReactNode }> = ({ children }) => (
  <div className="text-lg font-semibold tabular-nums sm:text-xl">{children}</div>
);

/** One more figure in a card, under a line. Its name is also what a screen reader calls it. */
export const Part: React.FC<{ label: string; tip?: React.ReactNode; children: React.ReactNode }> = ({ label, tip, children }) => (
  <div role="group" aria-label={label} className="min-w-0 space-y-1 border-t border-rule pt-3">
    <div className="flex items-center gap-1 text-sm text-ink-muted">
      <span className="font-semibold">{label}</span>
      {tip}
    </div>
    {children}
  </div>
);

/** A short word above its figure, for the plain part of a card. */
export const Fact: React.FC<{ name: string; wide?: boolean; children: React.ReactNode }> = ({ name, wide = false, children }) => (
  <div className={`min-w-0 ${wide ? "col-span-full" : ""}`}>
    <dt className="text-xs text-ink-muted">{name}</dt>
    <dd className="tabular-nums">{children}</dd>
  </div>
);

/** A section that is drawn as cards, with every figure one press away as a table. */
export const CardsOrTable: React.FC<{
  title: string;
  /** Which figures are shown, as cards and as a table. */
  choice?: React.ReactNode;
  note?: React.ReactNode;
  /** Shown with the cards only, when it changes nothing in the table. */
  control?: React.ReactNode;
  /** What the range covers, or another note on the cards alone. */
  cardsNote?: React.ReactNode;
  table: React.ReactNode;
  children: React.ReactNode;
}> = ({ title, choice, note, control, cardsNote, table, children }) => {
  const [asTable, setAsTable] = useState(false);
  const other = asTable ? "Show as cards" : "Show as table";
  return (
    <section className="min-w-0 space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-lg font-semibold tracking-tight">{title}</h2>
        <div className="flex min-w-0 max-w-full flex-wrap items-center gap-2">
          {choice}
          {!asTable && control}
          <Button size="sm" aria-label={`${other}: ${title}`} onClick={() => setAsTable((v) => !v)}>
            {other}
          </Button>
        </div>
      </div>
      {!asTable && cardsNote && <p className="text-sm text-ink-muted">{cardsNote}</p>}
      {asTable ? table : children}
      {note && <p className="text-sm text-ink-muted">{note}</p>}
    </section>
  );
};
