import React, { useMemo } from "react";
import type { components } from "../../../api/schema";
import { LedgerChart } from "../../../charts/LedgerChart";
import { Money } from "../../../components/money/Money";
import { formatDayMonth } from "../../../lib/istDate";
import { useRangedReport } from "../../hooks/useRangedReport";
import { useCurrency } from "../../lib/currency";
import {
  chartValue, Figure, Figures, NameCell, OpeningTable, Panel, several, shownIn, stackedBars, StockMoney, Sub, tableCell,
  useOpen, yearName, type PanelProps,
} from "./parts";

type Answer = components["schemas"]["TradingFeesResponse"];
type Sums = components["schemas"]["FeeSumsDto"];
type Side = components["schemas"]["FeeSideDto"];
type Charges = components["schemas"]["BrokerChargesDto"];

const TITLE = "Fees on buying and selling";
const NOT_IN_FILE = "The file these trades came from has no fees";

interface Look {
  currency: string | null;
  privacy: boolean;
}

const SideCell: React.FC<{ of: Side; share?: boolean } & Look> = ({ of, share = false, ...look }) => (
  <td className="num">
    {of.trades === 0 ? (
      <span className="text-xs text-ink-muted">None</span>
    ) : (
      <>
        <StockMoney of={of.fees} why={NOT_IN_FILE} {...look} />
        {share && of.pct !== null && <Sub>{of.pct}% of trades</Sub>}
        {of.fees !== null && of.fees_unknown > 0 && <Sub>{of.fees_unknown} not known</Sub>}
      </>
    )}
  </td>
);

const Row: React.FC<{ name: string; of: Sums; level?: 0 | 1; open?: boolean; onToggle?: () => void } & Look> = ({
  name, of, level = 0, open, onToggle, ...look
}) => (
  <tr>
    <NameCell
      level={level} name={name} open={open} onToggle={onToggle} about={`${name}: show each person`}
      note={of.total.trades > 0 && <>{several(of.total.trades, "trade")}, <StockMoney of={of.total.traded} {...look} /></>}
    />
    <SideCell of={of.buys} {...look} />
    <SideCell of={of.sales} {...look} />
    <SideCell of={of.total} share {...look} />
  </tr>
);

const Chart: React.FC<{ data: Answer; privacy: boolean; themeKey: string }> = ({ data, privacy, themeKey }) => {
  const view = useCurrency();
  const currency = shownIn(data.currency, view);
  const { years, stacks } = useMemo(() => {
    const years = [...data.years].reverse();
    const of = (side: "buys" | "sales") => years.map((y) => chartValue(y.total[side].fees, data.currency, view));
    return { years, stacks: [{ name: "On buys", values: of("buys") }, { name: "On sales", values: of("sales") }] };
  }, [data, view]);
  const option = useMemo(
    () => stackedBars(years.map((y) => `FY ${y.fy}`), stacks, { currency, privacy, colours: (t) => [t.main, t.compare] }),
    [years, stacks, currency, privacy]
  );
  const symbol = currency === "USD" ? "$" : "₹";
  return (
    <LedgerChart
      title="Fees each financial year"
      ariaSummary="Stacked bar chart of the fees on buys and on sales in each financial year."
      height={240}
      themeKey={`${themeKey}-fees-${privacy}-${currency}-${data.range.period}-${years.length}`}
      buildOption={option}
      tableHeaders={["Year", ...stacks.map((s) => `${s.name} (${symbol})`)]}
      tableRows={years.map((y, i) => [yearName(y.fy, data), ...stacks.map((s) => tableCell(s.values[i], privacy, currency))])}
    />
  );
};

/** What a broker's funds statement says for all of its days, whatever range is chosen above. */
const BrokerCharges: React.FC<{ of: Charges; privacy: boolean }> = ({ of, privacy }) => {
  const days = `${formatDayMonth(of.period_from)} to ${formatDayMonth(of.period_to)}`;
  return (
    <Figures label={`${of.broker} charges, ${of.label}`}>
      <Figure name={`${of.label}: charges on trades`} note={of.trade_charges === null ? "The statement and the trades on record don't agree" : `All trades, ${days}`}>
        <Money value={of.trade_charges} privacy={privacy} decimals={2} />
      </Figure>
      <Figure name="Other charges" note={`Account fees and the like, ${days}`}>
        <Money value={of.other_charges} privacy={privacy} decimals={2} />
      </Figure>
    </Figures>
  );
};

/** Fees on trades by year and person, and what an Indian broker's own statement says in all. */
export const TradingFees: React.FC<PanelProps & { bucket: "us_stocks" | "india_stocks" }> = ({
  panId, bucket, refreshToken, privacy, themeKey,
}) => {
  const [isOpen, toggle] = useOpen();
  const qs = new URLSearchParams({ bucket });
  if (panId) qs.set("pan_id", panId);
  // It is by year, so it starts with every year.
  const report = useRangedReport<Answer>("trading_fees", `/api/trading-fees?${qs}`, refreshToken, "ALL");
  const { data: loaded } = report;
  if (loaded && loaded.range.data_from === null && loaded.broker_charges.length === 0) return null;
  return (
    <Panel title={TITLE} report={report}>
      {(data) => {
        const { total } = data.total;
        const look = { currency: data.currency, privacy };
        const brokers = [...new Set(data.broker_charges.map((c) => c.broker))].join(" and ");
        return (
          <div className="space-y-3">
            {total.trades === 0 && <p className="text-sm text-ink-muted">Nothing was bought or sold in this period.</p>}
            {total.fees !== null && (
              <>
                <Figures label={`${TITLE}, totals`}>
                  <Figure name="All fees" note={several(total.trades, "trade")}><StockMoney of={total.fees} {...look} /></Figure>
                  <Figure name="Of the amount traded">{total.pct === null ? "—" : `${total.pct}%`}</Figure>
                  <Figure name="On buys" note={data.total.buys.trades === 0 && "Nothing bought"}><StockMoney of={data.total.buys.fees} why={NOT_IN_FILE} {...look} /></Figure>
                  <Figure name="On sales" note={data.total.sales.trades === 0 && "Nothing sold"}><StockMoney of={data.total.sales.fees} why={NOT_IN_FILE} {...look} /></Figure>
                </Figures>
                <Chart data={data} privacy={privacy} themeKey={themeKey} />
                <OpeningTable
                  name={TITLE}
                  columns={["Year", "On buys", "On sales", "All fees"]}
                  footer={
                    <>
                      <Row name="Total" of={data.total} {...look} />
                      {!panId && data.people.map((p) => <Row key={p.pan_id ?? p.label} name={p.label} of={p.sums} level={1} {...look} />)}
                    </>
                  }
                >
                  {data.years.map((y) => (
                    <React.Fragment key={y.fy}>
                      <Row
                        name={yearName(y.fy, data)} of={y.total} open={isOpen(y.fy)}
                        onToggle={panId || y.people.length === 0 ? undefined : () => toggle(y.fy)} {...look}
                      />
                      {!panId && isOpen(y.fy) && y.people.map((p) => <Row key={p.pan_id ?? p.label} name={p.label} of={p.sums} level={1} {...look} />)}
                    </React.Fragment>
                  ))}
                </OpeningTable>
              </>
            )}
            {total.fees_unknown > 0 && (
              <p className="text-sm text-ink-muted">
                The fees on {several(total.fees_unknown, "trade")} aren&apos;t known: the file they came from has none, so they
                can&apos;t be shown by trade or by year.
              </p>
            )}
            {data.broker_charges.map((c) => (
              <BrokerCharges key={`${c.pan_id ?? c.label}-${c.broker}`} of={c} privacy={privacy} />
            ))}
            {data.broker_charges.length > 0 && (
              <p className="text-sm text-ink-muted">
                From {brokers}&apos;s funds statement, for all of its days whatever range is chosen, and for everything traded
                there. It can&apos;t be split by year. Charges on trades (brokerage, taxes and exchange fees) are what the broker
                settled less the trades on record.
              </p>
            )}
            {total.fees !== null && (
              <p className="text-sm text-ink-muted">
                Percentages cover trades whose fee is known.
                {bucket === "us_stocks" && ` GST on money sent to the US isn't a trading fee. It is under Money sent to the US account.`}
              </p>
            )}
          </div>
        );
      }}
    </Panel>
  );
};
