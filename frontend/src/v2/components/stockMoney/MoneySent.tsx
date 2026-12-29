import React, { useMemo, useState } from "react";
import type { components } from "../../../api/schema";
import { Money } from "../../../components/money/Money";
import { Button, Callout } from "../../../components/ui";
import { formatDayMonth } from "../../../lib/istDate";
import { useRangedReport } from "../../hooks/useRangedReport";
import { useRemembered } from "../../hooks/useRemembered";
import { useCurrency } from "../../lib/currency";
import { Fact } from "../FigureCard";
import { fyLabel } from "../FlowCharts";
import { UsWallet } from "../UsWallet";
import { BankPayment } from "./BankPayment";
import { Drawing, useGroupColours } from "./Drawing";
import { stacks, type Stack } from "./drawings";
import { Choice, DetailTable, Dot, GroupTable, Incomplete, several, StockView, ViewCard, type DetailRow, type ViewProps } from "./StockView";

type Answer = components["schemas"]["UsTransfersResponse"];
type Sums = components["schemas"]["UsTransferSumsDto"];
type Transfer = components["schemas"]["UsTransferDto"];

const NAME = "Money sent";
const HOW: Record<string, string> = { sip: "SIP", sip_pattern: "SIP (estimated)", lump_sum: "Lump sum" };
const ABOUT = [
  "Rupees are what left your bank, GST included. HDFC Bank's amounts don't include GST, so it is added.",
  "The average rate is all the rupees divided by all the dollars. The rate before GST is in an open row.",
  "TCS is income tax paid ahead, so it is left out when your records give it.",
];

/** Rupees, dollars and the rate between them are the point here, so the currency switch leaves them alone. */
const Own: React.FC<{ value: string | null; privacy: boolean; currency?: "INR" | "USD"; decimals?: number }> = ({
  value, privacy, currency = "INR", decimals = 2,
}) => <Money value={value} privacy={privacy} currency={currency} decimals={decimals} keepCurrency />;

const cells = (of: Sums, privacy: boolean) => [
  <Own key="sent" value={of.count === 0 ? null : of.rupees} privacy={privacy} decimals={0} />,
  <Own key="got" value={of.dollars} privacy={privacy} currency="USD" />,
  <Own key="rate" value={of.rate} privacy={privacy} />,
];

const COLUMNS = ["Sent", "Received", "Rate"];

const Transfers: React.FC<{ of: Transfer[]; named: boolean; token: unknown; privacy: boolean }> = ({ of, named, token, privacy }) => {
  const [open, setOpen] = useState<number | null>(null);
  const rows = of.map((t, i): DetailRow => {
    const id = t.bank_txn_id;
    const about = `${formatDayMonth(t.day)}, ${t.label}`;
    return {
      key: `${t.day}-${i}`,
      label: formatDayMonth(t.day),
      note: (
        <>
          {[named && t.label, t.bank ?? "Bank not recorded", t.how && HOW[t.how]].filter(Boolean).join(" · ")}{" "}
          {id === null ? (
            t.bank_note && <span title={t.bank_note}>· no bank payment linked<span className="sr-only">: {t.bank_note}</span></span>
          ) : (
            <Button variant="link" size="sm" className="h-auto!" aria-expanded={open === id} aria-label={`Bank payment: ${about}`} onClick={() => setOpen(open === id ? null : id)}>
              Bank payment
            </Button>
          )}
        </>
      ),
      cells: [
        <Own key="sent" value={t.rupees} privacy={privacy} />,
        <Own key="got" value={t.dollars} privacy={privacy} currency="USD" />,
        <Own key="rate" value={t.rate} privacy={privacy} />,
      ],
      under: id !== null && open === id && <BankPayment id={id} token={token} privacy={privacy} />,
    };
  });
  return <DetailTable name="Transfers" columns={["Transfer", ...COLUMNS]} rows={rows} />;
};

const NOT_SAID = <span title="Your records don't say">—</span>;

/** The parts of a rate that only matter when it is looked into. */
const RateParts: React.FC<{ of: Sums; privacy: boolean }> = ({ of, privacy }) => {
  const part = (value: string | null, unknown: number) => (
    <>
      {value === null ? NOT_SAID : <Own value={value} privacy={privacy} />}
      {value !== null && unknown > 0 && <span className="text-ink-muted"> · {unknown} not known</span>}
    </>
  );
  return (
    <dl className="grid grid-cols-2 gap-x-6 gap-y-1 text-sm sm:flex sm:flex-wrap">
      <Fact name="Rate before GST">{part(of.rate_before_gst, 0)}</Fact>
      <Fact name="GST">{part(of.gst, of.gst_unknown)}</Fact>
      <Fact name="TCS">{part(of.tcs, of.tcs_unknown)}</Fact>
      <Fact name="Bank fee">{part(of.bank_fee, of.bank_fee_unknown)}</Fact>
    </dl>
  );
};

const idOf = (p: { pan_id: string | null; label: string }) => p.pan_id ?? p.label;

const Sent: React.FC<{ data: Answer; report: ReturnType<typeof useRangedReport<Answer>>; family: boolean } & ViewProps> = ({
  data, report, family, refreshToken, privacy,
}) => {
  const { sent, returned, transfers } = data;
  // In dollars, the bars are the dollars that arrived, not rupees converted at today's rate.
  const currency = useCurrency().choice === "USD" ? ("USD" as const) : ("INR" as const);
  const groupings = family ? (["year", "person"] as const) : (["year"] as const);
  const [by, setBy] = useRemembered<"year" | "person">("money_sent_by", groupings, "year");
  // Oldest first, as in the chart.
  const years = useMemo(() => [...sent.years].reverse(), [sent]);
  const people = sent.people;
  const colours = useGroupColours(people.length);
  const colourOf = (id: string) => (family ? colours[people.findIndex((p) => idOf(p) === id)] : undefined);

  const build = useMemo(() => {
    const amount = (s: Sums | undefined) => {
      const v = currency === "USD" ? s?.dollars : s?.rupees;
      return v == null || s?.count === 0 ? null : Number(v);
    };
    const rate = (s: Sums) => [`Average rate: ${s.rate === null ? "—" : privacy ? "₹••••" : `₹${Number(s.rate).toFixed(2)}`}`];
    const inYear = (year: (typeof years)[number], id: string) => year.people.find((p) => idOf(p) === id)?.sums;
    const parts: Stack[] =
      by === "year"
        ? people.map((p, i) => ({
            name: p.label,
            values: years.map((y) => amount(inYear(y, idOf(p)))),
            colour: (t) => (people.length > 1 ? colours[i] : t.main),
          }))
        : years.map((y, i) => ({
            name: y.fy,
            values: people.map((p) => amount(inYear(y, idOf(p)))),
            colour: (t) => t.main,
            // One colour, stronger towards now: years have an order, people don't.
            strength: years.length === 1 ? 1 : 0.3 + (0.7 * i) / (years.length - 1),
          }));
    const groups =
      by === "year"
        ? years.map((y) => ({ label: y.fy, total: amount(y.total), more: rate(y.total) }))
        : people.map((p) => ({ label: p.label, total: amount(p.sums), more: rate(p.sums) }));
    return stacks(groups, parts, { currency, privacy });
  }, [by, years, people, colours, currency, privacy]);

  const listed = (keep: (t: Transfer) => boolean, direction: Transfer["direction"] = "in") =>
    transfers.filter((t) => t.direction === direction && keep(t));
  const list = (of: Transfer[], named: boolean) => <Transfers of={of} named={named} token={refreshToken} privacy={privacy} />;
  const rows =
    by === "year"
      ? years.filter((y) => y.total.count > 0).map((y) => ({
          key: y.fy,
          label: `${fyLabel(y.fy, data)}${y.fy === data.current_fy ? " so far" : ""}`,
          cells: cells(y.total, privacy),
          detail: () => (
            <div className="space-y-3">
              {y.people.length > 1 && (
                <DetailTable
                  name="By person"
                  columns={["Person", ...COLUMNS]}
                  rows={y.people.map((p) => ({ key: idOf(p), label: <><Dot colour={colourOf(idOf(p))} />{p.label}</>, cells: cells(p.sums, privacy) }))}
                />
              )}
              <RateParts of={y.total} privacy={privacy} />
              {list(listed((t) => t.fy === y.fy), family)}
            </div>
          ),
        }))
      : people.map((p) => ({
          key: idOf(p),
          label: p.label,
          cells: cells(p.sums, privacy),
          detail: () => (
            <div className="space-y-3">
              <RateParts of={p.sums} privacy={privacy} />
              {list(listed((t) => idOf(t) === idOf(p)), false)}
            </div>
          ),
        }));

  const rupees = { name: "Rupees sent", value: <Own value={sent.total.rupees} privacy={privacy} decimals={0} /> };
  const dollars = { name: "Dollars received", value: <Own value={sent.total.dollars} privacy={privacy} currency="USD" /> };
  const [first, second] = currency === "USD" ? [dollars, rupees] : [rupees, dollars];
  return (
    <>
      <ViewCard
        name={NAME}
        about={ABOUT}
        top={{ ...first, facts: [second, { name: "Average rate", value: <Own value={sent.total.rate} privacy={privacy} /> }] }}
        choices={groupings.length > 1 && <Choice label="Group money sent by" value={by} onChange={setBy} items={[["year", "Year"], ["person", "Person"]]} />}
        range={report}
      >
        {sent.total.count === 0 ? (
          <p className="text-sm text-ink-muted">Nothing was sent in this period.</p>
        ) : (
          <Drawing build={build} summary={`Bar chart of money sent to the US account by ${by}. The table below has every figure.`} />
        )}
      </ViewCard>
      {(sent.total.dollars_unknown > 0 || sent.total.gst_unknown > 0) && (
        <Incomplete>
          {[
            sent.total.dollars_unknown > 0 && `Dollars not known for ${several(sent.total.dollars_unknown, "transfer")}`,
            sent.total.gst_unknown > 0 && `GST not known for ${several(sent.total.gst_unknown, "transfer")}`,
          ].filter(Boolean).join(" · ")}
        </Incomplete>
      )}
      {sent.total.count > 0 && (
        <GroupTable key={by} name={NAME} columns={[by === "year" ? "Year" : "Person", ...COLUMNS]} rows={rows} total={cells(sent.total, privacy)} />
      )}
      {returned.total.count > 0 && (
        <GroupTable
          name="Sent back to the bank"
          columns={["Sent back", "Received", "Dollars", "Rate"]}
          rows={[{
            key: "back", label: several(returned.total.count, "withdrawal"), cells: cells(returned.total, privacy),
            detail: () => list(listed(() => true, "out"), family),
          }]}
        />
      )}
    </>
  );
};

/** Transfers from a bank to a US broker by year or person, the rate paid, and the dollars not invested yet. */
export const MoneySent: React.FC<ViewProps> = (props) => {
  const { panId, refreshToken, privacy } = props;
  const qs = panId ? `?pan_id=${encodeURIComponent(panId)}` : "";
  // Each year is what this is for, so it starts with all of them.
  const report = useRangedReport<Answer>("us_transfers", `/api/us-transfers${qs}`, refreshToken, "ALL");
  return (
    <div className="space-y-5">
      <StockView name={NAME} report={report}>
        {(data) =>
          data.errors.length > 0 ? (
            <Callout tone="error" title="Transfers aren't shown: the saved list has a problem">{data.errors.join(" ")}</Callout>
          ) : (
            (data.range.data_from !== null) && <Sent data={data} report={report} family={!panId} {...props} />
          )
        }
      </StockView>
      <UsWallet panId={panId} bucket="us_stocks" refreshToken={refreshToken} privacy={privacy} />
    </div>
  );
};
