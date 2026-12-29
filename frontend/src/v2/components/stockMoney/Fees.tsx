import React, { useMemo } from "react";
import type { components } from "../../../api/schema";
import { Money } from "../../../components/money/Money";
import { formatDayMonth } from "../../../lib/istDate";
import { useRangedReport } from "../../hooks/useRangedReport";
import { useRemembered } from "../../hooks/useRemembered";
import { fromRupees, rupeesShownIn, useCurrency } from "../../lib/currency";
import type { StockBucket } from "../../lib/holdingsView";
import { fyLabel } from "../FlowCharts";
import { Drawing } from "./Drawing";
import { stacks } from "./drawings";
import {
  chartValue, Choice, DetailTable, GroupTable, Incomplete, several, shownIn, StockMoney, StockView, ViewCard,
  type FactProps, type ViewProps,
} from "./StockView";

type Answer = components["schemas"]["TradingFeesResponse"];
type Sums = components["schemas"]["FeeSumsDto"];
type Side = components["schemas"]["FeeSideDto"];

const NAME = "Fees";
const NOT_IN_FILE = "The file these trades came from has no fees";
const idOf = (p: { pan_id: string | null; label: string }) => p.pan_id ?? p.label;

/** The broker's own totals. They cover all of its statement's days and can't be split by year. */
function brokerFacts(data: Answer, privacy: boolean): FactProps[] {
  const of = data.broker_total;
  if (!of) return [];
  const names = [...new Set(data.broker_charges.map((c) => c.broker))].join(" and ");
  return [
    {
      name: `${names}: charges on trades`,
      value: <Money value={of.trade_charges} privacy={privacy} decimals={2} />,
      note: of.trade_charges === null ? "Statement and trades don't agree" : `${formatDayMonth(of.period_from)} to ${formatDayMonth(of.period_to)}`,
    },
    { name: `${names}: other charges`, value: <Money value={of.other_charges} privacy={privacy} decimals={2} /> },
  ];
}

const BROKER_ABOUT =
  "The broker's charges are for all of its funds statement's days, whatever range is chosen. Charges on trades are what it settled less the trades on record: brokerage, taxes and exchange fees. Other charges are account fees and the like.";

/** With no fee on any trade, the broker's totals are all there is: by person, as they have no years. */
const BrokerOnly: React.FC<{ data: Answer; privacy: boolean }> = ({ data, privacy }) => {
  const view = useCurrency();
  const [trades, other] = brokerFacts(data, privacy);
  const people = data.broker_charges;
  const build = useMemo(() => {
    const amount = (v: string | null) => (v === null ? null : fromRupees(Number(v), view));
    const on = people.map((p) => amount(p.trade_charges));
    const rest = people.map((p) => amount(p.other_charges));
    // The parts of a bar are written on it, as only the server adds amounts up.
    return stacks(
      people.map((p) => ({ label: p.label, total: null })),
      [
        { name: "On trades", values: on, colour: (t) => t.main },
        { name: "Other", values: rest, colour: (t) => t.compare },
      ],
      { currency: rupeesShownIn(view), privacy }
    );
  }, [people, view, privacy]);
  return (
    <>
      <ViewCard name={NAME} about={[BROKER_ABOUT, "Your trades came from a file without fees, so they can't be shown by year."]} top={{ ...trades, facts: [other] }}>
        {people.length > 1 && <Drawing build={build} summary="Bar chart of each person's charges. The table below has every figure." />}
      </ViewCard>
      <GroupTable
        name={NAME}
        columns={["Person", "On trades", "Other"]}
        rows={people.map((p) => ({
          key: `${idOf(p)}-${p.broker}`,
          label: p.label,
          cells: [<Money key="on" value={p.trade_charges} privacy={privacy} decimals={2} />, <Money key="other" value={p.other_charges} privacy={privacy} decimals={2} />],
          detail: () => <p className="text-sm">{p.broker}, {formatDayMonth(p.period_from)} to {formatDayMonth(p.period_to)}</p>,
        }))}
        total={[trades.value, other.value]}
      />
    </>
  );
};

const COLUMNS = ["Fees", "% of trades"];

const Paid: React.FC<{ data: Answer; report: ReturnType<typeof useRangedReport<Answer>>; family: boolean; privacy: boolean }> = ({
  data, report, family, privacy,
}) => {
  const view = useCurrency();
  const { currency } = data;
  const { total } = data.total;
  const look = { currency, privacy };
  const groupings = family ? (["year", "person"] as const) : (["year"] as const);
  const [by, setBy] = useRemembered<"year" | "person">("fees_by", groupings, "year");
  // Oldest first, as in the chart.
  const years = useMemo(() => [...data.years].reverse(), [data]);
  const build = useMemo(() => {
    const groups = by === "year" ? years.map((y) => ({ label: y.fy, sums: y.total })) : data.people.map((p) => ({ label: p.label, sums: p.sums }));
    const of = (side: keyof Sums) => groups.map((g) => chartValue(g.sums[side].fees, currency, view));
    const totals = of("total");
    return stacks(
      groups.map((g, i) => ({ label: g.label, total: totals[i], more: g.sums.total.pct === null ? [] : [`${g.sums.total.pct}% of trades`] })),
      [
        { name: "On buys", values: of("buys"), colour: (t) => t.main },
        { name: "On sales", values: of("sales"), colour: (t) => t.compare },
      ],
      { currency: shownIn(currency, view), privacy }
    );
  }, [by, years, data, currency, view, privacy]);

  const side = (of: Side, name: string) =>
    of.trades > 0 && <> · <StockMoney of={of.fees} why={NOT_IN_FILE} {...look} /> on {name}</>;
  const cells = (of: Sums) => [
    <StockMoney key="total" of={of.total.fees} why={NOT_IN_FILE} {...look} />,
    of.total.pct === null ? "—" : `${of.total.pct}%`,
  ];
  const yearName = (fy: string) => `${fyLabel(fy, data)}${fy === data.current_fy ? " so far" : ""}`;
  const made = (of: Sums, column: string, parts: { key: string; label: string; sums: Sums }[]) => (
    <div className="space-y-3">
      <p className="text-sm">
        {several(of.total.trades, "trade")}, <StockMoney of={of.total.traded} {...look} /> bought and sold
        {side(of.buys, "buys")}{side(of.sales, "sales")}
        {of.total.fees_unknown > 0 && ` · fee not known for ${of.total.fees_unknown}`}
      </p>
      {parts.length > 1 && <DetailTable name={`By ${column.toLowerCase()}`} columns={[column, ...COLUMNS]} rows={parts.map((p) => ({ key: p.key, label: p.label, cells: cells(p.sums) }))} />}
    </div>
  );
  const rows =
    by === "year"
      ? years.filter((y) => y.total.total.trades > 0).map((y) => ({
          key: y.fy, label: yearName(y.fy), cells: cells(y.total),
          detail: () => made(y.total, "Person", y.people.map((p) => ({ key: idOf(p), label: p.label, sums: p.sums }))),
        }))
      : data.people.map((p) => ({
          key: idOf(p), label: p.label, cells: cells(p.sums),
          detail: () => made(p.sums, "Year", years.flatMap((y) => {
            const own = y.people.find((x) => idOf(x) === idOf(p));
            return own ? [{ key: y.fy, label: yearName(y.fy), sums: own.sums }] : [];
          })),
        }));
  const broker = brokerFacts(data, privacy);
  const pct = total.pct === null ? "—" : `${total.pct}%`;
  return (
    <>
      <ViewCard
        name={NAME}
        about={[
          "Fees your files give for buying and selling. The percentage is of the trades whose fee is known.",
          broker.length > 0 ? BROKER_ABOUT : "GST on money sent to the US isn't a trading fee: it is under Money sent.",
        ]}
        top={{
          name: "Fees paid",
          value: <StockMoney of={total.fees} why={NOT_IN_FILE} {...look} />,
          note: broker.length > 0 && total.pct !== null && `${pct} of what you traded`,
          facts: broker.length > 0 ? broker : [{ name: "Of what you traded", value: pct }],
        }}
        choices={groupings.length > 1 && <Choice label="Group fees by" value={by} onChange={setBy} items={[["year", "Year"], ["person", "Person"]]} />}
        range={report}
      >
        {total.trades === 0 && <p className="text-sm text-ink-muted">Nothing was bought or sold in this period.</p>}
        {total.fees !== null && <Drawing build={build} summary={`Bar chart of fees on buys and on sales by ${by}. The table below has every figure.`} />}
      </ViewCard>
      {total.fees_unknown > 0 && <Incomplete>Fees not known for {several(total.fees_unknown, "trade")}: the file they came from has none</Incomplete>}
      {total.fees !== null && (
        <GroupTable key={by} name={NAME} columns={[by === "year" ? "Year" : "Person", ...COLUMNS]} rows={rows} total={cells(data.total)} />
      )}
    </>
  );
};

/** Fees on trades by year or person, and what an Indian broker's own statement says in all. */
export const Fees: React.FC<ViewProps & { bucket: StockBucket }> = ({ panId, bucket, refreshToken, privacy }) => {
  const qs = new URLSearchParams({ bucket });
  if (panId) qs.set("pan_id", panId);
  // It is by year, so it starts with every year.
  const report = useRangedReport<Answer>("trading_fees", `/api/trading-fees?${qs}`, refreshToken, "ALL");
  return (
    <StockView name={NAME} report={report}>
      {(data) =>
        data.broker_total && data.total.total.fees === null && report.period === "ALL" ? (
          <BrokerOnly data={data} privacy={privacy} />
        ) : (
          <Paid data={data} report={report} family={!panId} privacy={privacy} />
        )
      }
    </StockView>
  );
};
