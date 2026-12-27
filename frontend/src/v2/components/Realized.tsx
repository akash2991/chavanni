import React, { useState } from "react";
import type { components } from "../../api/schema";
import type { ScopedReport } from "../../hooks/useScopedReport";
import { formatDayMonth } from "../../lib/istDate";
import type { OverviewNavigate } from "../../lib/overview";
import { unitsText } from "../../lib/units";
import { Money } from "../../components/money/Money";
import { Button, Callout, Card, SegmentedControl, Select } from "../../components/ui";
import { ChevronDown, ChevronRight } from "../../components/ui/icons";
import { REALIZED_CARD_ID } from "./cards";
import { RealizedMoney } from "./RealizedMoney";

type RealizedProfitResponse = components["schemas"]["RealizedProfitResponse"];
type Row = components["schemas"]["RealizedRowDto"];
type Period = components["schemas"]["RealizedPeriodDto"];
type Holding = components["schemas"]["RealizedHoldingDto"];

const FIGURES = [
  { value: "gain", label: "Profit" },
  { value: "sale_value", label: "Sale value" },
  { value: "cost", label: "Cost" },
] as const;
type Figure = (typeof FIGURES)[number]["value"];

const LIFETIME = "lifetime";
const SALE_TYPES: Record<string, string> = {
  REDEMPTION: "Redemption",
  SWITCH_OUT: "Switch out",
  MERGER: "Merger fraction",
};

const periodOf = (row: Row, period: string): Period | undefined =>
  period === LIFETIME ? row.lifetime : row.by_fy[period];

const PeriodCell: React.FC<{ row: Row; period: string; figure: Figure; privacy: boolean }> = ({
  row,
  period,
  figure,
  privacy,
}) => {
  const found = periodOf(row, period);
  return (
    <td className="num">
      {found ? (
        <>
          <RealizedMoney
            period={found}
            currency={row.native_currency}
            figure={figure}
            privacy={privacy}
          />
          {found.inr.unknown_count > 0 && (
            <div className="text-xs font-normal text-warning whitespace-nowrap">
              {found.inr.unknown_count} unknown
            </div>
          )}
        </>
      ) : (
        <span className="text-xs text-ink-muted whitespace-nowrap">No sales</span>
      )}
    </td>
  );
};

const HoldingRows: React.FC<{
  holding: Holding;
  period: string;
  showOwner: boolean;
  privacy: boolean;
}> = ({ holding, period, showOwner, privacy }) => {
  const [open, setOpen] = useState(false);
  const { row } = holding;
  const totals = periodOf(row, period);
  if (!totals) return null;
  const sales = holding.sales.filter((s) => period === LIFETIME || s.fy === period);
  return (
    <tbody>
      <tr>
        <td className="min-w-[180px]">
          <Button
            variant="ghost"
            size="sm"
            aria-expanded={open}
            aria-label={`${open ? "Hide" : "Show"} sales of ${holding.name}, ${holding.owner_label}`}
            onClick={() => setOpen((v) => !v)}
            icon={open ? <ChevronDown aria-hidden /> : <ChevronRight aria-hidden />}
          >
            {sales.length === 1 ? "1 sale" : `${sales.length} sales`}
          </Button>
          <div className="font-semibold">{holding.name}</div>
          {showOwner && <div className="text-xs text-ink-muted">{holding.owner_label}</div>}
        </td>
        {FIGURES.map(({ value }) => (
          <PeriodCell key={value} row={row} period={period} figure={value} privacy={privacy} />
        ))}
      </tr>
      {open &&
        sales.map((sale) => (
          <tr key={sale.event_id}>
            <td className="text-sm text-ink-muted">
              <div>
                {formatDayMonth(sale.sold_on)} · {SALE_TYPES[sale.event_type] ?? "Sale"} ·{" "}
                {unitsText(sale.units)}
              </div>
              {sale.unknown_units && (
                <div className="text-warning">
                  {unitsText(sale.unknown_units)} left out. {sale.unknown_reason}
                </div>
              )}
            </td>
            {FIGURES.map(({ value }) => (
              <td key={value} className="num text-sm">
                <RealizedMoney
                  period={sale}
                  currency={row.native_currency}
                  figure={value}
                  privacy={privacy}
                />
              </td>
            ))}
          </tr>
        ))}
    </tbody>
  );
};

/** The profit figures a person looks for first: lifetime, this year, then each asset class. */
const Headline: React.FC<{ data: RealizedProfitResponse; total: Row; privacy: boolean }> = ({
  data,
  total,
  privacy,
}) => {
  const figures = [
    { key: LIFETIME, label: "Lifetime", row: total, period: total.lifetime },
    {
      key: "this-year",
      label: `This year (FY ${data.current_fy})`,
      row: total,
      period: total.by_fy[data.current_fy],
    },
    ...(data.classes.length > 1 ? data.classes : []).map((group) => ({
      key: group.key,
      label: `${group.label}, lifetime`,
      row: group.row,
      period: group.row.lifetime,
    })),
  ];
  return (
    <dl
      aria-label="Realized profit totals"
      className="flex flex-wrap items-start gap-x-8 gap-y-3 border-b border-rule px-3 py-3"
    >
      {figures.map(({ key, label, row, period }) => (
        <div key={key}>
          <dt className="text-sm text-ink-muted">{label}</dt>
          <dd className={`font-semibold tabular-nums ${key === LIFETIME ? "text-2xl" : "text-lg"}`}>
            {period ? (
              <RealizedMoney period={period} currency={row.native_currency} privacy={privacy} />
            ) : (
              <span className="text-sm font-normal text-ink-muted">No sales</span>
            )}
          </dd>
        </div>
      ))}
    </dl>
  );
};

/** What sales made or lost before tax, by asset class and year, down to each sale. */
export const Realized: React.FC<{
  report: ScopedReport<RealizedProfitResponse>;
  privacy: boolean;
  onNavigate: OverviewNavigate;
}> = ({ report, privacy, onNavigate }) => {
  const { data, failed, retry } = report;
  const [figure, setFigure] = useState<Figure>("gain");
  const [byPerson, setByPerson] = useState(false);
  const [showSales, setShowSales] = useState(false);
  const [chosenPeriod, setChosenPeriod] = useState(LIFETIME);

  const total = data?.total;
  if (!failed && !total) return null;

  const periods = [LIFETIME, ...(data?.fys ?? [])];
  const period = periods.includes(chosenPeriod) ? chosenPeriod : LIFETIME;
  const periodLabel = (p: string) => (p === LIFETIME ? "Lifetime" : `FY ${p}`);
  const severalPeople = (total?.members.length ?? 0) > 1;
  const unknown = total?.row.lifetime.inr.unknown_count ?? 0;
  const cells = (row: Row) =>
    periods.map((p) => <PeriodCell key={p} row={row} period={p} figure={figure} privacy={privacy} />);
  const personRows = (group: NonNullable<typeof total>) =>
    severalPeople &&
    byPerson &&
    group.members.map((m) => (
      <tr key={`${group.key}-${m.pan_id ?? m.label}`}>
        <td className="cv-sticky-col pl-6! font-normal text-ink-muted">{m.label}</td>
        {cells(m.row)}
      </tr>
    ));

  return (
    <section id={REALIZED_CARD_ID} tabIndex={-1} className="scroll-mt-16 space-y-2 outline-none">
      <h2 className="text-lg font-semibold tracking-tight">Realized profit and loss</h2>
      {failed && (
        <Callout
          tone="error"
          title="Realized profit and loss couldn't be loaded"
          action={
            <Button size="sm" onClick={retry}>
              Try again
            </Button>
          }
        >
          {failed}
        </Callout>
      )}
      {data && total && (
        <Card>
          <Headline data={data} total={total.row} privacy={privacy} />
          <div className="flex flex-wrap items-center gap-2 px-3 py-2">
            <SegmentedControl
              label="Figure"
              size="sm"
              value={figure}
              onValueChange={setFigure}
              items={FIGURES}
            />
            {severalPeople && (
              <Button size="sm" aria-pressed={byPerson} onClick={() => setByPerson((v) => !v)}>
                By person
              </Button>
            )}
          </div>
          <div
            className="overflow-x-auto"
            tabIndex={0}
            role="region"
            aria-label="Realized profit and loss table"
          >
            <table className="cv-ledger-table" aria-label="Realized profit and loss">
              <thead>
                <tr>
                  <th className="cv-sticky-col">Sold</th>
                  {periods.map((p) => (
                    <th key={p} className="num">
                      {periodLabel(p)}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {data.classes.map((group) => (
                  <React.Fragment key={group.key}>
                    <tr>
                      <td className="cv-sticky-col font-semibold">{group.label}</td>
                      {cells(group.row)}
                    </tr>
                    {personRows(group)}
                  </React.Fragment>
                ))}
              </tbody>
              <tfoot>
                <tr>
                  <td className="cv-sticky-col">Total</td>
                  {cells(total.row)}
                </tr>
                {personRows(total)}
              </tfoot>
            </table>
          </div>
          <div className="space-y-1 px-3 py-2 text-sm text-ink-muted">
            {unknown > 0 && (
              <p className="text-warning">
                {unknown === 1 ? "1 sale is" : `${unknown} sales are`} left out, in full or in part,
                because the cost, price or exchange rate isn&apos;t known. Sales by holding says why.
              </p>
            )}
            <p>
              Before tax: what sales brought in after charges, less what those units cost, oldest units
              first. The taxable gain can differ:{" "}
              <Button variant="link" size="sm" onClick={() => onNavigate("tax")}>
                see Tax
              </Button>
            </p>
            <p>
              Switching to another fund counts as selling the old one. Transfers, gifts and fund mergers
              don&apos;t count. Dividends and interest aren&apos;t included.
            </p>
            {data.stt_inr && (
              <p>
                <Money value={data.stt_inr} privacy={privacy} /> of securities transaction tax on these
                sales isn&apos;t taken off.
              </p>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-2 border-t border-rule px-3 py-2">
            <Button
              size="sm"
              aria-expanded={showSales}
              onClick={() => setShowSales((v) => !v)}
              icon={showSales ? <ChevronDown aria-hidden /> : <ChevronRight aria-hidden />}
            >
              Sales by holding
            </Button>
            {showSales && (
              <Select
                label="Period"
                className="w-40"
                size="sm"
                value={period}
                onValueChange={setChosenPeriod}
                options={periods.map((p) => ({ value: p, label: periodLabel(p) }))}
              />
            )}
          </div>
          {showSales && (
            <div
              className="overflow-x-auto"
              tabIndex={0}
              role="region"
              aria-label="Sales by holding table"
            >
              <table className="cv-ledger-table" aria-label="Sales by holding">
                <thead>
                  <tr>
                    <th>Holding</th>
                    {FIGURES.map((f) => (
                      <th key={f.value} className="num">
                        {f.label}
                      </th>
                    ))}
                  </tr>
                </thead>
                {data.holdings.map((holding) => (
                  <HoldingRows
                    key={`${holding.instrument_id}-${holding.pan_id ?? holding.owner_label}`}
                    holding={holding}
                    period={period}
                    showOwner={severalPeople}
                    privacy={privacy}
                  />
                ))}
              </table>
            </div>
          )}
        </Card>
      )}
    </section>
  );
};
