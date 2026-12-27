import React, { useEffect, useState } from "react";
import type { components } from "../../api/schema";
import { apiJson } from "../../lib/api";
import { formatDayMonth } from "../../lib/istDate";
import type { OverviewNavigate } from "../../lib/overview";
import { unitsText } from "../../lib/units";
import { DualMoney } from "../money/DualMoney";
import { Money } from "../money/Money";
import { Button, Callout, Card, SegmentedControl, Select } from "../ui";
import { ChevronDown, ChevronRight } from "../ui/icons";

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

const FigureMoney: React.FC<{
  period: Period;
  currency: string | null;
  figure: Figure;
  privacy: boolean;
}> = ({ period, currency, figure, privacy }) => (
  <DualMoney
    value={period.inr[figure]}
    native={period.native?.[figure]}
    nativeCurrency={currency}
    privacy={privacy}
    signed={figure === "gain"}
    showArrow={figure === "gain"}
  />
);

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
          <FigureMoney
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
                <FigureMoney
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

/** What sales made or lost before tax, by asset class and year, down to each sale. */
export const OverviewRealized: React.FC<{
  panId: string;
  bucket: string;
  /** Changes when the page's own data is loaded again, so this follows an import or an edit. */
  refreshToken: unknown;
  privacy: boolean;
  onNavigate: OverviewNavigate;
}> = ({ panId, bucket, refreshToken, privacy, onNavigate }) => {
  const scope = `${panId}|${bucket}`;
  const [loaded, setLoaded] = useState<{ scope: string; data: RealizedProfitResponse } | null>(null);
  const [error, setError] = useState<{ scope: string; message: string } | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [figure, setFigure] = useState<Figure>("gain");
  const [byPerson, setByPerson] = useState(false);
  const [showSales, setShowSales] = useState(false);
  const [chosenPeriod, setChosenPeriod] = useState(LIFETIME);

  useEffect(() => {
    const controller = new AbortController();
    const qs = new URLSearchParams({ bucket });
    if (panId) qs.set("pan_id", panId);
    apiJson<RealizedProfitResponse>(`/api/realized-profit?${qs}`, { signal: controller.signal })
      .then((data) => {
        if (controller.signal.aborted) return;
        setLoaded({ scope, data });
        setError(null);
      })
      .catch((err) => {
        if (controller.signal.aborted) return;
        setError({ scope, message: err instanceof Error ? err.message : "The server did not answer." });
      });
    return () => controller.abort();
  }, [scope, panId, bucket, refreshToken, attempt]);

  // Never another person's figures while the new ones load, nor old ones after a failed refresh.
  const failed = error?.scope === scope ? error.message : null;
  const data = !failed && loaded?.scope === scope ? loaded.data : null;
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
    <section className="space-y-2">
      <h2 className="text-lg font-semibold tracking-tight">Realized profit and loss</h2>
      {failed && (
        <Callout
          tone="error"
          title="Realized profit and loss couldn't be loaded"
          action={
            <Button size="sm" onClick={() => setAttempt((n) => n + 1)}>
              Try again
            </Button>
          }
        >
          {failed}
        </Callout>
      )}
      {data && total && (
        <Card>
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
