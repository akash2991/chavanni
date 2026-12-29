import type { EChartsOption } from "echarts";
import React, { useMemo, useState } from "react";
import type { components } from "../../../api/schema";
import { LedgerChart } from "../../../charts/LedgerChart";
import type { ChartTokens } from "../../../charts/theme";
import { Money } from "../../../components/money/Money";
import { Button, Callout } from "../../../components/ui";
import { formatDayMonth } from "../../../lib/istDate";
import { useRangedReport } from "../../hooks/useRangedReport";
import { useCurrency } from "../../lib/currency";
import { BankPayment } from "./BankPayment";
import {
  Figure, Figures, NameCell, OpeningTable, Panel, several, stackedBars, Sub, tableCell, useOpen, yearName,
  type PanelProps,
} from "./parts";

type Answer = components["schemas"]["UsTransfersResponse"];
type Group = components["schemas"]["UsTransferGroupDto"];
type Sums = components["schemas"]["UsTransferSumsDto"];
type Transfer = components["schemas"]["UsTransferDto"];

const TITLE = "Money sent to the US account";
const HOW: Record<string, string> = { sip: "SIP", sip_pattern: "SIP (estimated)", lump_sum: "Lump sum" };

/** Rupees, dollars and the rate between them are the point here, so the currency switch leaves them alone. */
const Own: React.FC<{ value: string | null; privacy: boolean; currency?: "INR" | "USD"; decimals?: number }> = ({
  value, privacy, currency = "INR", decimals = 2,
}) => <Money value={value} privacy={privacy} currency={currency} decimals={decimals} keepCurrency />;

const SumCells: React.FC<{ of: Sums; privacy: boolean }> = ({ of, privacy }) => (
  <>
    <td className="num"><Own value={of.count === 0 ? null : of.rupees} privacy={privacy} decimals={0} /></td>
    <td className="num">
      <Own value={of.dollars} privacy={privacy} currency="USD" />
      {of.dollars_unknown > 0 && of.dollars !== null && <Sub>{of.dollars_unknown} not known</Sub>}
    </td>
    <td className="num">
      <Own value={of.rate} privacy={privacy} />
      {of.rate_before_gst !== null && <Sub><Own value={of.rate_before_gst} privacy={privacy} /> before GST</Sub>}
    </td>
  </>
);

const TransferRow: React.FC<{ of: Transfer; level: 1 | 2; token: unknown; privacy: boolean }> = ({
  of: t, level, token, privacy,
}) => {
  const [open, setOpen] = useState(false);
  const about = `${formatDayMonth(t.day)}, ${t.label}`;
  return (
    <>
      <tr>
        <NameCell
          level={level}
          name={formatDayMonth(t.day)}
          note={
            <>
              {[t.bank ?? "Bank not recorded", t.how && HOW[t.how]].filter(Boolean).join(" · ")}
              {t.bank_txn_id !== null && (
                <Button
                  variant="link" size="sm" className="block!" aria-expanded={open}
                  aria-label={`Bank payment: ${about}`} onClick={() => setOpen((v) => !v)}
                >
                  {open ? "Hide bank payment" : "Bank payment"}
                </Button>
              )}
              {t.bank_note && <span className="block">{t.bank_note}</span>}
            </>
          }
        />
        <td className="num">
          <Own value={t.rupees} privacy={privacy} />
          {t.direction === "in" && (
            <Sub>{t.gst === null ? "GST not known" : <>with <Own value={t.gst} privacy={privacy} /> GST</>}</Sub>
          )}
        </td>
        <td className="num"><Own value={t.dollars} privacy={privacy} currency="USD" /></td>
        <td className="num"><Own value={t.rate} privacy={privacy} /></td>
      </tr>
      {open && t.bank_txn_id !== null && (
        <tr>
          <td colSpan={4} className="bg-surface-sunken whitespace-normal!">
            <BankPayment id={t.bank_txn_id} token={token} privacy={privacy} />
          </td>
        </tr>
      )}
    </>
  );
};

/** Each year with its people, down to each transfer. */
const ByYear: React.FC<{
  name: string;
  column: string;
  data: Answer;
  group: Group;
  direction: Transfer["direction"];
  family: boolean;
  token: unknown;
  privacy: boolean;
}> = ({ name, column, data, group, direction, family, token, privacy }) => {
  const [isOpen, toggle] = useOpen();
  const rowsOf = (fy: string, panId: string | null, level: 1 | 2) =>
    data.transfers
      .filter((t) => t.direction === direction && t.fy === fy && t.pan_id === panId)
      .map((t, i) => <TransferRow key={`${t.day}-${i}`} of={t} level={level} token={token} privacy={privacy} />);
  const count = (s: Sums) => several(s.count, direction === "in" ? "transfer" : "withdrawal");
  return (
    <OpeningTable
      name={name}
      columns={["Year", column, "Dollars", "Average rate"]}
      footer={
        <>
          <tr>
            <NameCell name="Total" note={count(group.total)} />
            <SumCells of={group.total} privacy={privacy} />
          </tr>
          {family && group.people.map((p) => (
            <tr key={p.pan_id ?? p.label}>
              <NameCell level={1} name={p.label} note={count(p.sums)} />
              <SumCells of={p.sums} privacy={privacy} />
            </tr>
          ))}
        </>
      }
    >
      {group.years.map((year) => {
        const only = family ? undefined : year.people[0];
        const label = yearName(year.fy, data);
        return (
          <React.Fragment key={year.fy}>
            <tr>
              <NameCell
                name={label}
                note={year.total.count === 0 ? "None" : count(year.total)}
                open={isOpen(year.fy)}
                about={`${label}: show each one`}
                onToggle={only && (() => toggle(year.fy))}
              />
              <SumCells of={year.total} privacy={privacy} />
            </tr>
            {only && isOpen(year.fy) && rowsOf(year.fy, only.pan_id, 1)}
            {family && year.people.map((p) => {
              const key = `${year.fy}-${p.pan_id ?? p.label}`;
              return (
                <React.Fragment key={key}>
                  <tr>
                    <NameCell
                      level={1} name={p.label} note={count(p.sums)} open={isOpen(key)}
                      about={`${p.label}, ${label}: show each one`} onToggle={() => toggle(key)}
                    />
                    <SumCells of={p.sums} privacy={privacy} />
                  </tr>
                  {isOpen(key) && rowsOf(year.fy, p.pan_id, 2)}
                </React.Fragment>
              );
            })}
          </React.Fragment>
        );
      })}
    </OpeningTable>
  );
};

const RATE_HEIGHT = 84;

/** The bars, with each year's average rate drawn above its bar on a scale of its own. */
function withRates(bars: (tokens: ChartTokens) => EChartsOption, labels: string[], rates: Array<number | null>, privacy: boolean) {
  return (tokens: ChartTokens): EChartsOption => {
    const base = bars(tokens);
    const known = rates.filter((r) => r !== null);
    const room = Math.max(1, (Math.max(...known) - Math.min(...known)) * 0.35);
    const rate = (v: unknown) => (typeof v !== "number" ? "—" : privacy ? "₹••••" : `₹${v.toFixed(2)}`);
    return {
      ...base,
      axisPointer: { link: [{ xAxisIndex: "all" }] },
      grid: [
        { left: 8, right: 24, top: RATE_HEIGHT + 16, bottom: 32, containLabel: true },
        { left: 56, right: 24, top: 24, height: RATE_HEIGHT - 32 },
      ],
      xAxis: [base.xAxis as object, { type: "category", gridIndex: 1, data: labels, show: false }],
      yAxis: [
        base.yAxis as object,
        { type: "value", gridIndex: 1, show: false, min: Math.min(...known) - room, max: Math.max(...known) + room },
      ],
      series: [
        ...(base.series as object[]),
        {
          name: "Average rate",
          type: "line",
          xAxisIndex: 1,
          yAxisIndex: 1,
          connectNulls: true,
          symbol: "circle",
          symbolSize: 7,
          lineStyle: { color: tokens.inkMuted, width: 2, type: "dashed" },
          itemStyle: { color: tokens.inkMuted },
          label: { show: true, position: "top", color: tokens.ink, fontSize: 11, formatter: ({ value }: { value: unknown }) => rate(value) },
          tooltip: { valueFormatter: rate },
          data: rates.map((r) => r ?? "-"),
        },
      ],
    } as EChartsOption;
  };
}

const Chart: React.FC<{ data: Answer; privacy: boolean; themeKey: string }> = ({ data, privacy, themeKey }) => {
  // In dollars, the bars are the dollars that arrived, not rupees converted at today's rate.
  const currency = useCurrency().choice === "USD" ? ("USD" as const) : ("INR" as const);
  const { labels, stacks, rates } = useMemo(() => {
    const years = [...data.sent.years].reverse();
    const value = (s: Sums | undefined) => {
      const v = currency === "USD" ? s?.dollars : s?.rupees;
      return v == null ? null : Number(v);
    };
    return {
      labels: years.map((y) => `FY ${y.fy}`),
      stacks: data.sent.people.map((p) => ({
        name: p.label,
        values: years.map((y) => value(y.people.find((x) => x.pan_id === p.pan_id)?.sums)),
      })),
      rates: years.map((y) => (y.total.rate === null ? null : Number(y.total.rate))),
    };
  }, [data, currency]);
  const option = useMemo(() => {
    const bars = stackedBars(labels, stacks, { currency, privacy });
    return rates.some((r) => r !== null) ? withRates(bars, labels, rates, privacy) : bars;
  }, [labels, stacks, rates, currency, privacy]);
  const symbol = currency === "USD" ? "$" : "₹";
  return (
    <LedgerChart
      title={currency === "USD" ? "Dollars received each year" : "Rupees sent each year"}
      subtitle="Line: average rate paid for a dollar, GST included"
      ariaSummary="Stacked bar chart of money sent in each financial year by person, with each year's average exchange rate."
      height={320}
      themeKey={`${themeKey}-us-sent-${privacy}-${currency}-${data.range.period}-${labels.length}`}
      buildOption={option}
      tableHeaders={["Year", ...stacks.map((s) => `${s.name} (${symbol})`), "Average rate (₹)"]}
      tableRows={labels.map((label, i) => [
        label,
        ...stacks.map((s) => tableCell(s.values[i], privacy, currency)),
        rates[i] === null ? "—" : privacy ? "₹ •••••" : rates[i].toFixed(2),
      ])}
    />
  );
};

/** What isn't in the figures, in one line each. */
const Notes: React.FC<{ of: Sums; privacy: boolean }> = ({ of, privacy }) => (
  <div className="space-y-1 text-sm text-ink-muted">
    <p>
      The average rate is all the rupees divided by all the dollars. Rupees are what left your bank, GST included
      {of.gst !== null && <> (<Own value={of.gst} privacy={privacy} />)</>}.
    </p>
    {of.gst_unknown > 0 && <p>GST isn&apos;t known for {several(of.gst_unknown, "transfer")}, so any charged on top is missing.</p>}
    {of.dollars_unknown > 0 && (
      <p>The dollars aren&apos;t known for {several(of.dollars_unknown, "transfer")}, left out of the average rate.</p>
    )}
    <p>
      TCS: {of.tcs === null ? "— (your records don't say)" : <Own value={of.tcs} privacy={privacy} />}
      {of.tcs !== null && `, left out of these figures as it is income tax paid ahead${of.tcs_unknown > 0 ? `; not known for ${of.tcs_unknown}` : ""}`}
      . Bank fee: {of.bank_fee === null ? "— (your records don't say)" : <Own value={of.bank_fee} privacy={privacy} />}
      {of.bank_fee !== null && of.bank_fee_unknown > 0 && ` (not known for ${of.bank_fee_unknown})`}.
    </p>
  </div>
);

/** Transfers from a bank to a US broker by year and person, the rate paid, and money sent back. */
export const UsTransfers: React.FC<PanelProps> = ({ panId, refreshToken, privacy, themeKey }) => {
  const qs = panId ? `?pan_id=${encodeURIComponent(panId)}` : "";
  // Each year is what this is for, so it starts with all of them.
  const report = useRangedReport<Answer>("us_transfers", `/api/us-transfers${qs}`, refreshToken, "ALL");
  if (report.data && report.data.range.data_from === null && report.data.errors.length === 0) return null;
  return (
    <Panel title={TITLE} report={report}>
      {(data) => {
        const { sent, returned } = data;
        const shared = { data, family: !panId, token: refreshToken, privacy };
        if (data.errors.length > 0) {
          return (
            <Callout tone="error" title="Transfers aren't shown: the saved list has a problem">
              {data.errors.join(" ")}
            </Callout>
          );
        }
        return (
          <div className="space-y-3">
            {sent.total.count === 0 ? (
              <p className="text-sm text-ink-muted">Nothing was sent in this period.</p>
            ) : (
              <>
                <Figures label={`${TITLE}, totals`}>
                  <Figure name="Sent" note={several(sent.total.count, "transfer")}>
                    <Own value={sent.total.rupees} privacy={privacy} decimals={0} />
                  </Figure>
                  <Figure name="Received"><Own value={sent.total.dollars} privacy={privacy} currency="USD" /></Figure>
                  <Figure
                    name="Average rate, GST included"
                    note={sent.total.rate_before_gst !== null && (
                      <><Own value={sent.total.rate_before_gst} privacy={privacy} /> before GST</>
                    )}
                  >
                    <Own value={sent.total.rate} privacy={privacy} />
                  </Figure>
                </Figures>
                <Chart data={data} privacy={privacy} themeKey={themeKey} />
                <ByYear name={TITLE} column="Rupees sent" group={sent} direction="in" {...shared} />
                <Notes of={sent.total} privacy={privacy} />
              </>
            )}
            {returned.total.count > 0 && (
              <div className="space-y-2">
                <h3 className="text-base font-semibold">Money sent back to the bank</h3>
                <p className="text-sm text-ink-muted">Not taken off the figures above.</p>
                <ByYear name="Money sent back to the bank" column="Rupees received" group={returned} direction="out" {...shared} />
              </div>
            )}
          </div>
        );
      }}
    </Panel>
  );
};
