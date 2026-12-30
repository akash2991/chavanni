import React, { useState } from "react";
import type { components } from "../../../api/schema";
import { InfoTip } from "../../../components/common/InfoTip";
import { Button, Card, cx, SegmentedControl } from "../../../components/ui";
import { ChevronDown, ChevronRight } from "../../../components/ui/icons";
import type { RangeChoice, RangedReport } from "../../hooks/useRangedReport";
import { fromRupees, rupeesShownIn, showsNative, type CurrencyView } from "../../lib/currency";
import { LoadError } from "../LoadError";
import { DualMoney } from "../money/DualMoney";
import { PanelRange } from "../PanelRange";

export type Amount = components["schemas"]["StockAmountDto"];

/** What every view is told about the page. */
export interface ViewProps {
  panId: string;
  /** Changes when the page's own data is loaded again. */
  refreshToken: unknown;
  privacy: boolean;
}

export const several = (n: number, one: string) => `${n.toLocaleString("en-IN")} ${one}${n === 1 ? "" : "s"}`;

/** An amount as the currency switch asks for it; "—" when it isn't known. */
export const StockMoney: React.FC<{ of: Amount | null | undefined; currency: string | null; privacy: boolean; why?: string }> = ({
  of, currency, privacy, why,
}) =>
  of ? (
    <DualMoney value={of.inr} native={of.native} nativeCurrency={currency} privacy={privacy} decimals={2} />
  ) : (
    <span className="text-ink-muted" title={why}>—</span>
  );

/** The currency a chart of these amounts is in. */
export const shownIn = (currency: string | null, view: CurrencyView): "INR" | "USD" =>
  currency === "USD" && showsNative(currency, view) ? "USD" : rupeesShownIn(view);

/** The same amount as a chart's number; null when it isn't known. */
export function chartValue(of: Amount | null, currency: string | null, view: CurrencyView): number | null {
  if (of === null) return null;
  if (of.native !== null && showsNative(currency, view)) return Number(of.native);
  return of.inr === null ? null : fromRupees(Number(of.inr), view);
}

export interface FactProps {
  name: string;
  value: React.ReactNode;
  note?: React.ReactNode;
}

export interface EvenFigure extends FactProps {
  /** Smaller, after the figure on its line. */
  beside?: React.ReactNode;
  quiet?: boolean;
}

/** The first thing to read: one number, and at most two facts beside it. */
export const ViewTop: React.FC<FactProps & { mark?: React.ReactNode; facts: FactProps[] }> = ({ name, value, note, mark, facts }) => (
  <dl className="flex flex-wrap items-start gap-x-12 gap-y-3">
    <div className="w-full min-w-0 sm:w-auto sm:min-w-64">
      <dt className="flex flex-wrap items-center gap-x-1.5 text-sm text-ink-muted">{name}{mark}</dt>
      <dd>
        <span className="block font-serif-display text-3xl leading-tight font-semibold tracking-tight tabular-nums">{value}</span>
        {note && <span className="block text-sm text-ink-muted">{note}</span>}
      </dd>
    </div>
    {facts.map((f) => (
      <div key={f.name} className="min-w-0">
        <dt className="text-sm text-ink-muted">{f.name}</dt>
        <dd>
          <span className="block text-lg leading-8 font-semibold tabular-nums">{f.value}</span>
          {f.note && <span className="block text-sm text-ink-muted">{f.note}</span>}
        </dd>
      </div>
    ))}
  </dl>
);

/** Figures of equal weight side by side, two to a line on a phone where they fit. A `quiet` one steps back. */
const FigureRow: React.FC<{ figures: EvenFigure[] }> = ({ figures }) => (
  <dl className="flex flex-wrap items-start gap-x-4 gap-y-3 md:gap-x-14">
    {figures.map((f) => (
      <div key={f.name} className="max-md:grow max-md:basis-2/5">
        <dt className="text-sm text-ink-muted">{f.name}</dt>
        <dd>
          <span className={cx("flex flex-wrap items-baseline gap-x-2.5 tabular-nums", f.quiet ? "text-lg leading-10" : "font-serif-display text-xl leading-10 font-semibold tracking-tight sm:text-2xl sm:leading-10 xl:text-3xl")}>
            {f.value}
            {f.beside && <span className="font-sans text-base tracking-normal sm:text-lg">{f.beside}</span>}
          </span>
          {f.note && <span className="block text-sm text-ink-muted">{f.note}</span>}
        </dd>
      </div>
    ))}
  </dl>
);

export function Choice<V extends string>({ label, value, onChange, items }: {
  label: string;
  value: V;
  onChange: (value: V) => void;
  items: ReadonlyArray<readonly [V, string]>;
}) {
  if (items.length < 2) return null;
  return <SegmentedControl label={label} size="sm" value={value} onValueChange={onChange} items={items.map(([v, name]) => ({ value: v, label: name }))} />;
}

export const PIE_OR_BARS = [["pie", "Pie"], ["bars", "Bars"]] as const;

/** The number, the choices and the chart, always in this order. The table goes under it. */
export const ViewCard: React.FC<{
  /** The view's name, for a screen reader and the "?". */
  name: string;
  top?: Omit<React.ComponentProps<typeof ViewTop>, "mark"> & { mark?: React.ReactNode };
  /** What the card is about now, with its mark and how to undo a choice. */
  title?: React.ReactNode;
  /** In place of `top`, for figures that are read together. */
  figures?: EvenFigure[];
  /** What the figures mean, behind the "?". */
  about?: string[];
  /** Grouping, then chart type. */
  choices?: React.ReactNode;
  range?: RangeChoice;
  children?: React.ReactNode;
}> = ({ name, top, title, figures, about = [], choices, range, children }) => (
  <Card>
    <div className="space-y-3 p-4">
      {title && <div className="flex min-h-7 flex-wrap items-center gap-x-2 gap-y-1">{title}</div>}
      {top && (
        <ViewTop
          {...top}
          mark={<>{about.length > 0 && <InfoTip label={name} ariaLabel={`About ${name}`} explanation={about.join("\n")} />}{top.mark}</>}
        />
      )}
      {figures && <FigureRow figures={figures} />}
      {(choices || range) && (
        <div className="flex flex-wrap items-center gap-2">
          {choices}
          {range && <PanelRange of={name} range={range} className="sm:ml-auto" />}
        </div>
      )}
      {children}
    </div>
  </Card>
);

/** One view of a stock tab, once its report is there. */
export function StockView<T>({ name, report, children }: {
  name: string;
  report: RangedReport<T>;
  children: (data: T) => React.ReactNode;
}) {
  const { data, failed, retry } = report;
  return (
    <section aria-label={name} aria-busy={report.loading} className="min-w-0 space-y-3">
      <h2 className="sr-only">{name}</h2>
      {failed && <LoadError title={`${name}: couldn't be loaded`} message={failed} onRetry={retry} />}
      {!data && !failed && <p role="status" className="text-sm text-ink-muted">Loading…</p>}
      {data && children(data)}
    </section>
  );
}

/** The one line that stays in view: something that makes the figures wrong or incomplete. */
export const Incomplete: React.FC<{ children: React.ReactNode }> = ({ children }) => (
  <p role="note" className="text-sm text-warning">{children}</p>
);

export const Dot: React.FC<{ colour: string | undefined }> = ({ colour }) =>
  colour ? <span aria-hidden className="mr-2 inline-block size-2.5 shrink-0 rounded-full align-baseline" style={{ background: colour }} /> : null;

/** `className` goes on every cell of the column. */
export type Column = string | { name: string; className: string };
const nameOf = (c: Column) => (typeof c === "string" ? c : c.name);
const classOf = (c: Column | undefined) => typeof c === "object" && c.className;

export interface GroupRow {
  key: string;
  label: string;
  colour?: string;
  cells: React.ReactNode[];
  /** Drawn once the row is open. */
  detail?: () => React.ReactNode;
}

/** The chart's groups again, one line each, in its order. A row opens to what it is made of. */
export const GroupTable: React.FC<{ name: string; columns: Column[]; rows: GroupRow[]; total?: React.ReactNode[] }> = ({
  name, columns, rows, total,
}) => {
  const [open, setOpen] = useState<ReadonlySet<string>>(new Set());
  const toggle = (key: string) =>
    setOpen((now) => {
      const next = new Set(now);
      if (!next.delete(key)) next.add(key);
      return next;
    });
  return (
    <Card className="overflow-hidden">
      <div className="overflow-x-auto" tabIndex={0} role="region" aria-label={`${name} table`}>
        <table className="cv-ledger-table max-sm:text-xs max-sm:[&_:is(td,th)]:px-1.5!" aria-label={name}>
          <thead>
            <tr>{columns.map((c, i) => <th key={nameOf(c)} className={cx(i > 0 && "num", classOf(c))}>{nameOf(c)}</th>)}</tr>
          </thead>
          <tbody>
            {rows.map((row) => {
              const shown = open.has(row.key);
              return (
                <React.Fragment key={row.key}>
                  <tr className={row.detail && "cursor-pointer"} onClick={row.detail && (() => toggle(row.key))}>
                    <td className="whitespace-normal!">
                      {row.detail ? (
                        <Button
                          variant="ghost"
                          size="sm"
                          className="h-auto! min-h-7 px-0! text-left text-ink! whitespace-normal! normal-case!"
                          aria-expanded={shown}
                          onClick={(e) => {
                            e.stopPropagation();
                            toggle(row.key);
                          }}
                          icon={shown ? <ChevronDown aria-hidden /> : <ChevronRight aria-hidden />}
                        >
                          <span className={cx("font-semibold", row.label.length > 10 ? "whitespace-normal" : "whitespace-nowrap")}><Dot colour={row.colour} />{row.label}</span>
                        </Button>
                      ) : (
                        <span className="font-semibold"><Dot colour={row.colour} />{row.label}</span>
                      )}
                    </td>
                    {row.cells.map((c, i) => <td key={i} className={cx("num", classOf(columns[i + 1]))}>{c}</td>)}
                  </tr>
                  {shown && row.detail && (
                    <tr>
                      <td colSpan={columns.length} className="bg-surface-sunken whitespace-normal!">{row.detail()}</td>
                    </tr>
                  )}
                </React.Fragment>
              );
            })}
          </tbody>
          {total && rows.length > 1 && (
            <tfoot>
              <tr>
                <td>Total</td>
                {total.map((c, i) => <td key={i} className={cx("num", classOf(columns[i + 1]))}>{c}</td>)}
              </tr>
            </tfoot>
          )}
        </table>
      </div>
    </Card>
  );
};

export interface DetailRow {
  key: React.Key;
  label: React.ReactNode;
  note?: React.ReactNode;
  cells: React.ReactNode[];
  /** Under the row, across it. */
  under?: React.ReactNode;
}

const FIRST = 10;

/** What an open row is made of: the first few lines, then all of them. `under`: its columns are those of the table it is in. */
export const DetailTable: React.FC<{ name: string; columns: Column[]; rows: DetailRow[]; under?: boolean }> = ({ name, columns, rows, under }) => {
  const [all, setAll] = useState(false);
  if (rows.length === 0) return null;
  // One or two hidden rows aren't worth a button.
  const shown = all || rows.length <= FIRST + 2 ? rows : rows.slice(0, FIRST);
  return (
    <div>
      <div className="overflow-x-auto">
        <table className="w-full text-sm max-sm:text-xs" aria-label={name}>
          <thead className={cx(under && "sr-only")}>
            <tr>
              {columns.map((c, i) => (
                <th key={nameOf(c)} className={cx("py-1 text-xs font-normal text-ink-muted", i > 0 ? "pl-3 text-right" : "text-left", classOf(c))}>{nameOf(c)}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {shown.map((row) => (
              <React.Fragment key={row.key}>
                <tr className="border-t border-rule">
                  <td className="py-1! whitespace-normal!">
                    {row.label}
                    {row.note && <span className="text-ink-muted"> · {row.note}</span>}
                  </td>
                  {row.cells.map((c, i) => <td key={i} className={cx("py-1! pl-3 text-right whitespace-nowrap tabular-nums", classOf(columns[i + 1]))}>{c}</td>)}
                </tr>
                {row.under && <tr><td colSpan={columns.length} className="pb-2 whitespace-normal!">{row.under}</td></tr>}
              </React.Fragment>
            ))}
          </tbody>
        </table>
      </div>
      {shown.length < rows.length && (
        <Button size="sm" variant="ghost" onClick={() => setAll(true)}>Show all {rows.length}</Button>
      )}
    </div>
  );
};
