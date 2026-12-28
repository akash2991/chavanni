import React, { useLayoutEffect, useRef, useState } from "react";
import type { components } from "../../../api/schema";
import type { RangedReport } from "../../hooks/useRangedReport";
import { LoadError } from "../LoadError";
import { PanelRange, type DateRange } from "../PanelRange";
import { monthLabel, Rupees } from "./bankShared";
import { Button, Card, cx } from "../../../components/ui";
import { chartSwatches, fmtCompactInr } from "../../../lib/overview";
import { ShareBar, ShareRing } from "../drawings";
import { count, digitsHidden, shortMonth, type BankOverview } from "./bankText";
import { Change } from "./Totals";

type BankMonths = components["schemas"]["BankMonthsResponse"];
type Line = BankOverview["by_category"][number];

export type OpenCategory = (category: string, direction: "in" | "out") => void;

const Lines: React.FC<{
  rows: Line[];
  labels: Map<string, string>;
  /** The colour of each bar, by its place in the list. */
  bar: (at: number) => string;
  privacy: boolean;
  onOpen: OpenCategory;
}> = ({ rows, labels, bar, privacy, onOpen }) => (
  <ul>
    {rows.map((row, i) => (
      <li key={row.category + row.direction} className="py-1">
        <div className="flex items-start justify-between gap-3">
          <Button
            variant="link"
            size="sm"
            className="h-auto! min-h-7 min-w-0 shrink! whitespace-normal! text-left"
            onClick={() => onOpen(row.category, row.direction)}
          >
            {labels.get(row.category) ?? row.category}
          </Button>
          <div className="shrink-0 text-right">
            <span className="font-semibold tabular-nums">
              <Rupees value={row.amount} privacy={privacy} whole />
            </span>
            {row.share !== null && <span className="text-sm text-ink-muted"> {row.share}%</span>}
            <div className="text-xs text-ink-muted">
              {count(row.count, "payment")}
              {row.change !== null && (
                <>
                  {" · "}
                  <Change value={row.change} privacy={privacy} />
                </>
              )}
            </div>
          </div>
        </div>
        {row.share !== null && (
          <ShareBar pct={Number(row.share)} className={bar(i)} />
        )}
      </li>
    ))}
  </ul>
);

// The ring has a colour each for nine categories; the smallest share the last one.
const LAST = chartSwatches.length - 1;
const ringColour = (at: number) => chartSwatches[Math.min(at, LAST)];

/** The largest categories as they are, and the rest as one part. */
function ringParts(rows: Line[], labels: Map<string, string>) {
  const parts = rows
    .filter((r) => r.share !== null)
    .map((r) => ({ label: labels.get(r.category) ?? r.category, pct: Math.max(0, Number(r.share)) }));
  if (parts.length <= LAST + 1) return parts;
  return [
    ...parts.slice(0, LAST),
    { label: "The rest", pct: Math.round(parts.slice(LAST).reduce((sum, p) => sum + p.pct, 0) * 10) / 10 },
  ];
}

/** Spending and income by category, with investments apart. Shares and changes come from the server. */
export const Categories: React.FC<{ data: BankOverview; privacy: boolean; onOpen: OpenCategory }> = ({
  data, privacy, onOpen,
}) => {
  const labels = new Map(data.categories.map((c) => [c.key, c.label]));
  const of = (group: Line["group"]) => data.by_category.filter((c) => c.group === group);
  const spending = of("spending");
  const list = (rows: Line[], bar: (at: number) => string) =>
    rows.length > 0 ? (
      <Lines rows={rows} labels={labels} bar={bar} privacy={privacy} onOpen={onOpen} />
    ) : (
      <p className="text-sm text-ink-muted">Nothing in this period.</p>
    );
  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-5">
      <section className="min-w-0 space-y-2 lg:col-span-3">
        <h2 className="text-lg font-semibold tracking-tight">Where the money went</h2>
        <Card className="grid grid-cols-1 items-center gap-x-6 gap-y-3 px-4 py-3 sm:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
          {spending.length > 0 && (
            <ShareRing
              label="Ring chart of each category's share of the money that went out. The list beside it gives the figures."
              parts={ringParts(spending, labels)}
            >
              <span className="text-xs text-ink-muted">Money out</span>
              <span className="text-lg font-semibold tabular-nums">
                {fmtCompactInr(Number(data.totals.spending), privacy)}
              </span>
            </ShareRing>
          )}
          {list(spending, ringColour)}
        </Card>
      </section>
      <div className="min-w-0 space-y-4 lg:col-span-2">
        <section className="space-y-2">
          <h2 className="text-lg font-semibold tracking-tight">Where it came from</h2>
          <Card className="px-4 py-3">{list(of("income"), () => "bg-gain")}</Card>
        </section>
        <section className="space-y-2">
          <h2 className="text-lg font-semibold tracking-tight">Your own investments</h2>
          <Card className="px-4 py-3">{list(of("investments"), () => "")}</Card>
        </section>
      </div>
    </div>
  );
};

/** "Dec 2025 to Dec 2026, whole months": a bar is never part of a month. */
function monthsText({ start, end, data_from: from }: DateRange): string {
  const [first, last] = [(start ?? from ?? end).slice(0, 7), end.slice(0, 7)];
  const later = from !== null && from.slice(0, 7) > first ? ` · data starts ${monthLabel(from.slice(0, 7))}` : "";
  return `${monthLabel(first)} to ${monthLabel(last)}, whole months${later}`;
}

const Key: React.FC = () => (
  <span className="flex items-center gap-3 text-sm text-ink-muted">
    <span className="flex items-center gap-1.5">
      <span aria-hidden className="size-2 rounded-full bg-gain" /> In
    </span>
    <span className="flex items-center gap-1.5">
      <span aria-hidden className="size-2 rounded-full bg-loss" /> Out
    </span>
  </span>
);

const MonthTable: React.FC<{ months: BankMonths["months"]; privacy: boolean }> = ({ months, privacy }) => (
  <div className="max-h-72 overflow-auto" tabIndex={0} role="region" aria-label="Money in and out by month, as a table">
    <table className="cv-ledger-table" aria-label="Money in and out by month">
      <thead>
        <tr>
          <th>Month</th>
          <th className="num">In</th>
          <th className="num">Out</th>
        </tr>
      </thead>
      <tbody>
        {[...months].reverse().map((m) => (
          <tr key={m.month}>
            <td>{monthLabel(m.month)}{m.missing.length > 0 && "*"}</td>
            <td className="num"><Rupees value={m.income} privacy={privacy} whole /></td>
            <td className="num"><Rupees value={m.spending} privacy={privacy} whole /></td>
          </tr>
        ))}
      </tbody>
    </table>
  </div>
);

/** Bars for each month of the range; pressing one shows that month. Long ranges scroll sideways. */
export const Months: React.FC<{
  report: RangedReport<BankMonths>;
  /** The month shown now, or "". */
  selected: string;
  privacy: boolean;
  onSelect: (month: string) => void;
}> = ({ report, selected, privacy, onSelect }) => {
  const { data, failed, retry, loading } = report;
  const months = data?.months ?? [];
  const [asTable, setAsTable] = useState(false);
  const bars = useRef<HTMLUListElement>(null);
  // Newest first in view, or the month chosen when it is further back.
  useLayoutEffect(() => {
    const list = bars.current;
    if (!list) return;
    list.scrollLeft = list.scrollWidth;
    const chosen = list.querySelector<HTMLElement>('[data-chosen="true"]');
    if (chosen && chosen.offsetLeft < list.scrollLeft) list.scrollLeft = chosen.offsetLeft;
  }, [data, asTable]);
  if (failed) return <LoadError title="Months couldn't be loaded" message={failed} onRetry={retry} />;
  const top = Math.max(1, ...months.flatMap((m) => [Number(m.income), Number(m.spending)]));
  const height = (value: string | null) => ({ height: `${(Math.max(0, Number(value)) / top) * 100}%` });
  const other = asTable ? "Show as chart" : "Show as table";
  return (
    <Card as="section" className="flex min-w-0 flex-col gap-3 p-4" aria-busy={loading}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <h2 className="text-base font-semibold tracking-tight">Invested and taken out, by month</h2>
          {data && <p className="text-xs text-ink-muted">{monthsText(data.range)}</p>}
        </div>
        <div className="flex min-w-0 max-w-full flex-wrap items-center gap-2">
          <PanelRange of="Invested and taken out, by month" range={report} />
          <Button size="sm" aria-label={`${other}: money in and out by month`} onClick={() => setAsTable(!asTable)}>
            {other}
          </Button>
        </div>
      </div>
      {!data ? (
        <p role="status" className="text-sm text-ink-muted">Loading…</p>
      ) : months.length === 0 ? (
        <p className="text-sm text-ink-muted">No statement covers these months.</p>
      ) : asTable ? (
        <MonthTable months={months} privacy={privacy} />
      ) : (
        <>
          <Key />
          <div className="relative flex flex-1 flex-col pl-14">
            {/* The scale: the tallest bar, half of it and nothing, level with the bars. */}
            <div aria-hidden className="pointer-events-none absolute inset-x-0 bottom-7 top-2 text-xs text-ink-muted">
              {[1, 0.5, 0].map((part) => (
                <div key={part} className="absolute right-0 left-14 border-t border-dashed border-rule" style={{ bottom: `${part * 100}%` }}>
                  <span className="absolute right-full -translate-y-1/2 pr-2 whitespace-nowrap">{fmtCompactInr(top * part, privacy)}</span>
                </div>
              ))}
            </div>
            <ul ref={bars} className="relative flex min-h-48 flex-1 gap-1 overflow-x-auto">
              {months.map((m) => (
                <li key={m.month} data-chosen={m.month === selected} className="min-w-8 flex-1 sm:min-w-11">
                  <button
                    type="button"
                    aria-pressed={m.month === selected}
                    onClick={() => onSelect(m.month)}
                    className={cx(
                      "motion-colors flex size-full flex-col rounded-item pt-2 text-center hover:bg-surface-hover",
                      m.month === selected && "bg-accent-soft"
                    )}
                  >
                    <span aria-hidden className="flex flex-1 items-end justify-center gap-0.5">
                      <span className="w-1/3 max-w-6 rounded-t-sm bg-gain" style={height(m.income)} />
                      <span className="w-1/3 max-w-6 rounded-t-sm bg-loss" style={height(m.spending)} />
                    </span>
                    <span
                      className={cx(
                        "flex h-7 items-center justify-center text-xs whitespace-nowrap",
                        m.month === selected && "font-semibold"
                      )}
                    >
                      <span aria-hidden>{shortMonth(m.month)}<span className="max-sm:hidden">&nbsp;{m.month.slice(2, 4)}</span>{m.missing.length > 0 && "*"}</span>
                      <span className="sr-only">
                        {monthLabel(m.month)}: in <Rupees value={m.income} privacy={privacy} whole />, out{" "}
                        <Rupees value={m.spending} privacy={privacy} whole />
                        {m.missing.length > 0 && `, no full statement for ${digitsHidden(m.missing.join(", "), privacy)}`}
                      </span>
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          </div>
        </>
      )}
      {months.some((m) => m.missing.length > 0) && (
        <p className="text-xs text-ink-muted">* A statement is missing, so the month may be too low.</p>
      )}
    </Card>
  );
};
