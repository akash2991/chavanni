import React, { useMemo, useState } from "react";
import type { components } from "../../../api/schema";
import { LedgerChart } from "../../../charts/LedgerChart";
import { Button, SegmentedControl } from "../../../components/ui";
import { formatDayMonth } from "../../../lib/istDate";
import { useRangedReport } from "../../hooks/useRangedReport";
import { useCurrency } from "../../lib/currency";
import { monthLabel } from "../bank/bankShared";
import {
  chartValue, Figure, Figures, NameCell, OpeningTable, Panel, several, shownIn, stackedBars, StockMoney, tableCell,
  useOpen, yearName, type PanelProps,
} from "./parts";

type Answer = components["schemas"]["StockDividendsResponse"];
type Sums = components["schemas"]["DividendSumsDto"];
type Average = components["schemas"]["DividendAverageDto"];
type Payment = components["schemas"]["DividendPaymentDto"];
type Stock = components["schemas"]["DividendStockDto"];

const NO_TAX = "Your records don't say how much tax was withheld";
const FIRST = 10;

const Cells: React.FC<{ of: Sums | Payment; currency: string | null; privacy: boolean }> = ({ of, ...look }) => (
  <>
    <td className="num"><StockMoney of={of.gross} {...look} /></td>
    <td className="num"><StockMoney of={of.tax} why={NO_TAX} {...look} /></td>
    <td className="num"><StockMoney of={of.net} why={NO_TAX} {...look} /></td>
  </>
);

const AverageFigure: React.FC<{ name: string; of: Average | null; none: string; currency: string | null; privacy: boolean }> = ({
  name, of, none, ...look
}) => (
  <Figure
    name={name}
    note={of === null ? none : of.net === null ? "Before tax" : (
      <>Before tax. <StockMoney of={of.tax} {...look} /> tax, <StockMoney of={of.net} {...look} /> received</>
    )}
  >
    <StockMoney of={of?.gross ?? null} why={none} {...look} />
  </Figure>
);

/** One share: what it paid, and each payment once it is open. */
const StockRows: React.FC<{ stock: Stock; level: 0 | 1; owner: string; currency: string | null; privacy: boolean }> = ({
  stock, level, owner, ...look
}) => {
  const [open, setOpen] = useState(false);
  return (
    <>
      <tr>
        <NameCell
          level={level} name={stock.name} open={open} about={`${stock.name}, ${owner}: show each dividend`}
          note={`${several(stock.sums.count, "payment")}, last ${formatDayMonth(stock.payments[0].day)}`}
          onToggle={() => setOpen((v) => !v)}
        />
        <Cells of={stock.sums} {...look} />
      </tr>
      {open && stock.payments.map((p) => (
        <tr key={p.event_id}>
          <NameCell level={level === 0 ? 1 : 2} name={formatDayMonth(p.day)} note={p.reinvested && "Reinvested in more shares"} />
          <Cells of={p} {...look} />
        </tr>
      ))}
    </>
  );
};

const ByStock: React.FC<{ data: Answer; family: boolean; privacy: boolean }> = ({ data, family, privacy }) => {
  const [isOpen, toggle] = useOpen();
  const [all, setAll] = useState(false);
  const look = { currency: data.currency, privacy };
  const only = family ? undefined : data.people[0];
  return (
    <div className="space-y-2">
      <OpeningTable
        name={family ? "Dividends by person and share" : "Dividends by share"}
        columns={[family ? "Person" : "Share", "Before tax", "Tax", "Received"]}
        footer={<tr><NameCell name="Total" note={several(data.total.count, "payment")} /><Cells of={data.total} {...look} /></tr>}
      >
        {only
          ? (all ? only.stocks : only.stocks.slice(0, FIRST)).map((s) => (
              <StockRows key={s.instrument_id} stock={s} level={0} owner={only.label} {...look} />
            ))
          : data.people.map((p) => {
              const key = p.pan_id ?? p.label;
              return (
                <React.Fragment key={key}>
                  <tr>
                    <NameCell
                      name={p.label} open={isOpen(key)} about={`${p.label}: show each share`} onToggle={() => toggle(key)}
                      note={
                        <>
                          {several(p.stocks.length, "share")}
                          {p.average_month && <>, <StockMoney of={p.average_month.gross} {...look} /> a month</>}
                        </>
                      }
                    />
                    <Cells of={p.sums} {...look} />
                  </tr>
                  {isOpen(key) && p.stocks.map((s) => (
                    <StockRows key={s.instrument_id} stock={s} level={1} owner={p.label} {...look} />
                  ))}
                </React.Fragment>
              );
            })}
      </OpeningTable>
      {only && only.stocks.length > FIRST && (
        <Button size="sm" variant="ghost" onClick={() => setAll((v) => !v)}>
          {all ? "Show fewer" : `Show all ${only.stocks.length} shares`}
        </Button>
      )}
    </div>
  );
};

const Chart: React.FC<{ data: Answer; privacy: boolean; themeKey: string }> = ({ data, privacy, themeKey }) => {
  const view = useCurrency();
  const [by, setBy] = useState<"month" | "year">("month");
  const currency = shownIn(data.currency, view);
  const { labels, stacks } = useMemo(() => {
    const bars =
      by === "month"
        ? data.months.map((m) => ({ label: monthLabel(m.month), sums: m.sums }))
        : [...data.years].reverse().map((y) => ({ label: `FY ${y.fy}`, sums: y.sums }));
    const of = (pick: (s: Sums) => Sums["gross"] | null) =>
      bars.map((b) => chartValue(pick(b.sums), data.currency, view));
    const known = data.total.tax !== null;
    return {
      labels: bars.map((b) => b.label),
      stacks: [
        ...(known ? [{ name: "Received", values: of((s) => s.net) }, { name: "Tax withheld", values: of((s) => s.tax) }] : []),
        ...(data.total.tax_unknown > 0
          ? [{ name: known ? "Before tax, tax not known" : "Before tax", values: of((s) => s.tax_unknown_gross) }]
          : []),
      ],
    };
  }, [data, by, view]);
  const option = useMemo(
    () => stackedBars(labels, stacks, { currency, privacy, colours: (t) => (data.total.tax === null ? [t.main] : [t.main, t.compare, t.inkMuted]) }),
    [labels, stacks, currency, privacy, data]
  );
  const symbol = currency === "USD" ? "$" : "₹";
  return (
    <LedgerChart
      title={by === "month" ? "Dividends each month" : "Dividends each financial year"}
      ariaSummary={`Stacked bar chart of dividends by ${by}: what was received and the tax withheld.`}
      height={260}
      themeKey={`${themeKey}-dividends-${privacy}-${currency}-${by}-${data.range.period}-${labels.length}-${stacks.length}`}
      buildOption={option}
      headerExtra={
        <SegmentedControl
          label="Dividends by" size="sm" value={by} onValueChange={setBy}
          items={[{ value: "month", label: "Month" }, { value: "year", label: "Year" }]}
        />
      }
      tableHeaders={[by === "month" ? "Month" : "Year", ...stacks.map((s) => `${s.name} (${symbol})`)]}
      tableRows={labels.map((label, i) => [
        by === "year" ? yearName(data.years[data.years.length - 1 - i].fy, data) : label,
        ...stacks.map((s) => tableCell(s.values[i], privacy, currency)),
      ])}
    />
  );
};

/** Dividends on shares and ETFs: averages, by month and year, and down to each payment. */
export const Dividends: React.FC<PanelProps & { bucket: "us_stocks" | "india_stocks" }> = ({
  panId, bucket, refreshToken, privacy, themeKey,
}) => {
  const qs = new URLSearchParams({ bucket });
  if (panId) qs.set("pan_id", panId);
  const report = useRangedReport<Answer>("stock_dividends", `/api/stock-dividends?${qs}`, refreshToken);
  const { data: loaded } = report;
  if (loaded && loaded.range.data_from === null && loaded.without_amount === 0) return null;
  return (
    <Panel title="Dividends" report={report}>
      {(data) => {
        const { total, currency } = data;
        const look = { currency, privacy };
        return (
          <div className="space-y-3">
            {total.count === 0 ? (
              <p className="text-sm text-ink-muted">No dividend was paid in this period.</p>
            ) : (
              <>
                <Figures label="Dividends, averages and totals">
                  <AverageFigure name="Average a month" of={data.average_month} none="Not known" {...look} />
                  <AverageFigure name="Average a year" of={data.average_year} none="Needs 12 months" {...look} />
                  <Figure name="Total before tax" note={several(total.count, "payment")}><StockMoney of={total.gross} {...look} /></Figure>
                  <Figure name="Tax withheld" note={total.tax === null && "Not in your records"}><StockMoney of={total.tax} why={NO_TAX} {...look} /></Figure>
                  <Figure name="Received" note={total.net === null && "Not known without the tax"}><StockMoney of={total.net} why={NO_TAX} {...look} /></Figure>
                </Figures>
                <p className="text-sm text-ink-muted">
                  Averages divide the total by {several(data.months_counted ?? 0, "calendar month")}, this month and months
                  without a dividend included, starting no earlier than your first dividend. A year is 12 such months.
                </p>
                <Chart data={data} privacy={privacy} themeKey={themeKey} />
                <ByStock key={panId} data={data} family={!panId} privacy={privacy} />
              </>
            )}
            <div className="space-y-1 text-sm text-ink-muted">
              {total.tax !== null && total.tax_unknown > 0 && (
                <p>
                  Tax isn&apos;t on record for {several(total.tax_unknown, "payment")} of{" "}
                  <StockMoney of={total.tax_unknown_gross} {...look} /> before tax, so they are in neither tax withheld nor received.
                </p>
              )}
              {total.reinvested > 0 && <p>{several(total.reinvested, "dividend")} bought more shares instead of arriving as cash.</p>}
              {data.without_amount > 0 && <p>{several(data.without_amount, "dividend")} with no amount on record: in no figure here.</p>}
            </div>
          </div>
        );
      }}
    </Panel>
  );
};
