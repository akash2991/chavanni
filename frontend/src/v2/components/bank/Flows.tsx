import React, { useState } from "react";
import { monthLabel, Rupees } from "../../../components/bank/bankShared";
import { Button, Card, cx, IconButton } from "../../../components/ui";
import { ChevronRight } from "../../../components/ui/icons";
import { count, digitsHidden, type BankOverview } from "./bankText";
import { Change } from "./Totals";

type Line = BankOverview["by_category"][number];

export type OpenCategory = (category: string, direction: "in" | "out") => void;

const Lines: React.FC<{
  rows: Line[];
  labels: Map<string, string>;
  bar: string;
  privacy: boolean;
  onOpen: OpenCategory;
}> = ({ rows, labels, bar, privacy, onOpen }) => (
  <ul>
    {rows.map((row) => (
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
          <div aria-hidden className="h-1.5 overflow-hidden rounded-full bg-surface-track">
            <div className={cx("h-full", bar)} style={{ width: `${row.share}%` }} />
          </div>
        )}
      </li>
    ))}
  </ul>
);

/** Spending and income by category, with investments apart. Shares and changes come from the server. */
export const Categories: React.FC<{ data: BankOverview; privacy: boolean; onOpen: OpenCategory }> = ({
  data, privacy, onOpen,
}) => {
  const labels = new Map(data.categories.map((c) => [c.key, c.label]));
  const of = (group: Line["group"]) => data.by_category.filter((c) => c.group === group);
  const list = (rows: Line[], bar: string) =>
    rows.length > 0 ? (
      <Lines rows={rows} labels={labels} bar={bar} privacy={privacy} onOpen={onOpen} />
    ) : (
      <p className="text-sm text-ink-muted">Nothing in this period.</p>
    );
  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-5">
      <section className="min-w-0 space-y-2 lg:col-span-3">
        <h2 className="text-lg font-semibold tracking-tight">Where the money went</h2>
        <Card className="px-4 py-3">{list(of("spending"), "bg-chart-compare")}</Card>
      </section>
      <div className="min-w-0 space-y-4 lg:col-span-2">
        <section className="space-y-2">
          <h2 className="text-lg font-semibold tracking-tight">Where it came from</h2>
          <Card className="px-4 py-3">{list(of("income"), "bg-chart-main")}</Card>
        </section>
        <section className="space-y-2">
          <h2 className="text-lg font-semibold tracking-tight">Your own investments</h2>
          <Card className="px-4 py-3">{list(of("investments"), "")}</Card>
        </section>
      </div>
    </div>
  );
};

const SHOWN = 12;
const STEP = 6;

/** Bars for each month; pressing one shows that month. Phones show six at a time. */
export const Months: React.FC<{
  data: BankOverview;
  /** The month shown now, or "". */
  selected: string;
  privacy: boolean;
  onSelect: (month: string) => void;
}> = ({ data, selected, privacy, onSelect }) => {
  const { months } = data;
  const at = months.findIndex((m) => m.month === selected);
  const [moved, setMoved] = useState<number | null>(null);
  const end = moved ?? (at < 0 ? months.length : Math.min(months.length, Math.max(at + 3, STEP)));
  const shown = months.slice(Math.max(0, end - SHOWN), end);
  const top = Math.max(1, ...shown.flatMap((m) => [Number(m.income), Number(m.spending)]));
  const height = (value: string | null) => ({ height: `${(Math.max(0, Number(value)) / top) * 100}%` });
  return (
    <section className="min-w-0 space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-lg font-semibold tracking-tight">By month</h2>
        <div className="flex items-center gap-3 text-sm text-ink-muted">
          <span className="flex items-center gap-1.5">
            <span aria-hidden className="size-2 rounded-full bg-chart-main" /> In
          </span>
          <span className="flex items-center gap-1.5">
            <span aria-hidden className="size-2 rounded-full bg-chart-compare" /> Out
          </span>
          <span className="flex">
            <IconButton label="Earlier months" size="sm" disabled={end <= STEP} onClick={() => setMoved(Math.max(STEP, end - STEP))}>
              <ChevronRight className="rotate-180" />
            </IconButton>
            <IconButton label="Later months" size="sm" disabled={end >= months.length} onClick={() => setMoved(Math.min(months.length, end + STEP))}>
              <ChevronRight />
            </IconButton>
          </span>
        </div>
      </div>
      <Card className="p-3">
        <ul className="flex gap-1">
          {shown.map((m, i) => (
            <li key={m.month} className={cx("min-w-0 max-w-24 flex-1", i < shown.length - STEP && "hidden sm:block")}>
              <button
                type="button"
                aria-pressed={m.month === selected}
                onClick={() => onSelect(m.month)}
                className={cx(
                  "motion-colors block w-full rounded-item border px-0.5 pb-1 pt-2 text-center hover:bg-surface-hover",
                  m.month === selected ? "border-accent bg-accent-soft" : "border-transparent"
                )}
              >
                <span aria-hidden className="flex h-24 items-end justify-center gap-0.5">
                  <span className="w-2/5 bg-chart-main" style={height(m.income)} />
                  <span className="w-2/5 bg-chart-compare" style={height(m.spending)} />
                </span>
                <span className="block text-xs">{monthLabel(m.month)}{m.missing.length > 0 && "*"}</span>
                <span className="sr-only">
                  : in <Rupees value={m.income} privacy={privacy} whole />, out{" "}
                  <Rupees value={m.spending} privacy={privacy} whole />
                  {m.missing.length > 0 && `, no full statement for ${digitsHidden(m.missing.join(", "), privacy)}`}
                </span>
              </button>
            </li>
          ))}
        </ul>
        {shown.some((m) => m.missing.length > 0) && (
          <p className="mt-2 text-xs text-ink-muted">* A statement is missing, so the month may be too low.</p>
        )}
      </Card>
    </section>
  );
};
