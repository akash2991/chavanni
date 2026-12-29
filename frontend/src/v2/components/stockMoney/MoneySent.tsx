import React, { useMemo, useState } from "react";
import type { components } from "../../../api/schema";
import { Money } from "../../../components/money/Money";
import { Button, Callout, cx } from "../../../components/ui";
import { ChevronDown, ChevronRight } from "../../../components/ui/icons";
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
import { Choice, DetailTable, Dot, GroupTable, Incomplete, several, StockView, ViewCard, type Column, type DetailRow, type ViewProps } from "./StockView";

type Answer = components["schemas"]["UsTransfersResponse"];
type Sums = components["schemas"]["UsTransferSumsDto"];
type Transfer = components["schemas"]["UsTransferDto"];
type Part = components["schemas"]["UsTransferPartDto"];
type Kind = Part["kind"];
type By = "year" | "person" | "type";
/** The figures a sum of transfers and one transfer share. */
type Figures = Pick<Sums, "withdrawn" | "tcs" | "gst" | "received" | "dollars" | "rate">;

const NAME = "Money sent";
const KIND: Record<Kind, string> = { sip: "SIP", lump_sum: "Lump sum" };
const ABOUT = [
  "Withdrawn is all that left your bank. Less TCS and GST, it is what was received in rupees and turned into dollars.",
  "The rate is what a dollar cost you: GST is in it, and TCS isn't, as it is income tax paid ahead.",
  "₹0 TCS means the other figures already add up to the withdrawal.",
  "HDFC Bank's amounts don't include GST, so it is added to them.",
];
// Of one width at every level, so that an open row's figures stay under the same headings.
const COLUMNS: Column[] = [
  { name: "Withdrawn", className: "md:w-32" },
  // A phone has no room for these: they are in the open row.
  { name: "TCS", className: "max-md:hidden md:w-28" },
  { name: "GST", className: "max-md:hidden md:w-24" },
  { name: "Received", className: "max-md:hidden md:w-32" },
  { name: "Dollars", className: "md:w-32" },
  { name: "Rate", className: "md:w-24" },
];
const BACK_COLUMNS = ["Received", "Dollars", "Rate"];

/** Rupees, dollars and the rate between them are the point here, so the currency switch leaves them alone. */
const Own: React.FC<{ value: string | null; privacy: boolean; currency?: "INR" | "USD"; decimals?: number }> = ({
  value, privacy, currency = "INR", decimals = 0,
}) =>
  value === null ? (
    <span className="text-ink-muted" title="Your records don't say">—</span>
  ) : (
    <Money value={value} privacy={privacy} currency={currency} decimals={decimals} keepCurrency />
  );

/** One transfer has its paise, to be checked against the bank; a sum is in whole rupees. */
const backCells = (of: Figures, privacy: boolean, decimals = 0) => [
  <Own key="rupees" value={of.withdrawn} privacy={privacy} decimals={decimals} />,
  <Own key="dollars" value={of.dollars} privacy={privacy} currency="USD" decimals={2} />,
  <Own key="rate" value={of.rate} privacy={privacy} decimals={2} />,
];
const cells = (of: Figures, privacy: boolean, decimals = 0) => {
  const [withdrawn, ...dollars] = backCells(of, privacy, decimals);
  return [withdrawn, ...([of.tcs, of.gst, of.received].map((v, i) => <Own key={i} value={v} privacy={privacy} decimals={decimals} />)), ...dollars];
};

/** The columns a phone has no room for, and what no column has. */
const More: React.FC<{ of: Figures; extra?: Sums; privacy: boolean }> = ({ of, extra, privacy }) => {
  const narrow = [["TCS", of.tcs], ["GST", of.gst], ["Received", of.received]] as const;
  const rest = extra && ([["Rate before GST", extra.rate_before_gst, 2], ["Bank fee", extra.bank_fee, 0]] as const).filter(([, v]) => v !== null);
  return (
    <dl className={cx("flex flex-wrap gap-x-5 gap-y-1 text-sm max-sm:text-xs", !rest?.length && "md:hidden")}>
      {narrow.map(([name, v]) => <div key={name} className="md:hidden"><Fact name={name}><Own value={v} privacy={privacy} /></Fact></div>)}
      {rest?.map(([name, v, decimals]) => <Fact key={name} name={name}><Own value={v} privacy={privacy} decimals={decimals} /></Fact>)}
    </dl>
  );
};

const Transfers: React.FC<{ of: Transfer[]; named?: boolean; back?: boolean; token: unknown; privacy: boolean }> = ({ of, named, back, token, privacy }) => {
  const [open, setOpen] = useState<number | null>(null);
  const rows = of.map((t, i): DetailRow => {
    const id = t.bank_txn_id;
    const about = `${formatDayMonth(t.day)}, ${t.label}`;
    return {
      key: `${t.day}-${i}`,
      label: formatDayMonth(t.day),
      note: (
        <>
          {[named && t.label, t.bank ?? "Bank not recorded"].filter(Boolean).join(" · ")}{" "}
          {id === null ? (
            t.bank_note && <span title={t.bank_note}>· no bank payment linked<span className="sr-only">: {t.bank_note}</span></span>
          ) : (
            <Button variant="link" size="sm" className="h-auto!" aria-expanded={open === id} aria-label={`Bank payment: ${about}`} onClick={() => setOpen(open === id ? null : id)}>
              Bank payment
            </Button>
          )}
        </>
      ),
      cells: (back ? backCells : cells)(t, privacy, 2),
      under: id !== null && open === id && (
        <div className="space-y-2">
          {!back && <More of={t} privacy={privacy} />}
          <BankPayment id={id} token={token} privacy={privacy} />
        </div>
      ),
    };
  });
  return <DetailTable name="Transfers" columns={["Transfer", ...(back ? BACK_COLUMNS : COLUMNS)]} rows={rows} under={!back} />;
};

const idOf = (p: { pan_id: string | null; label: string }) => p.pan_id ?? p.label;

/** What a group is made of. Each part opens to its transfers. */
const Parts: React.FC<{
  parts: Part[];
  nameOf: (part: Part) => React.ReactNode;
  transfersOf: (part: Part) => Transfer[];
  token: unknown;
  privacy: boolean;
}> = ({ parts, nameOf, transfersOf, token, privacy }) => {
  const [open, setOpen] = useState<string | null>(null);
  const rows = parts.map((part): DetailRow => {
    const key = `${part.fy} ${idOf(part)} ${part.kind}`;
    const shown = open === key;
    return {
      key,
      label: (
        <Button
          variant="ghost" size="sm" className="h-auto! min-h-7 px-0! text-left text-ink! whitespace-normal! normal-case!"
          aria-expanded={shown} onClick={() => setOpen(shown ? null : key)}
          icon={shown ? <ChevronDown aria-hidden /> : <ChevronRight aria-hidden />}
        >
          <span>{nameOf(part)}<span className="text-ink-muted"> · {several(part.sums.count, "transfer")}</span></span>
        </Button>
      ),
      cells: cells(part.sums, privacy),
      under: shown && (
        <div className="-mr-1.5 sm:-mr-3 space-y-2 border-l-2 border-rule pl-3">
          <More of={part.sums} privacy={privacy} />
          <Transfers of={transfersOf(part)} token={token} privacy={privacy} />
        </div>
      ),
    };
  });
  return <DetailTable name="Made of" columns={["Made of", ...COLUMNS]} rows={rows} under />;
};

const Sent: React.FC<{ data: Answer; report: ReturnType<typeof useRangedReport<Answer>>; family: boolean } & ViewProps> = ({
  data, report, family, refreshToken, privacy,
}) => {
  const { sent, returned, transfers, kinds, parts } = data;
  // In dollars, the bars are the dollars that arrived, not rupees converted at today's rate.
  const currency = useCurrency().choice === "USD" ? ("USD" as const) : ("INR" as const);
  const groupings: By[] = family ? ["year", "person", "type"] : ["year", "type"];
  const [by, setBy] = useRemembered<By>("money_sent_by", groupings, "year");
  // Oldest first, as in the chart.
  const years = useMemo(() => [...sent.years].reverse(), [sent]);
  const people = sent.people;
  const colours = useGroupColours(people.length);
  const colourOf = (id: string) => (people.length > 1 ? colours[people.findIndex((p) => idOf(p) === id)] : undefined);
  const yearName = (fy: string) => `${fyLabel(fy, data)}${fy === data.current_fy ? " so far" : ""}`;

  const build = useMemo(() => {
    const amount = (s: Sums | undefined) => {
      const v = currency === "USD" ? s?.dollars : s?.withdrawn;
      return v == null || s?.count === 0 ? null : Number(v);
    };
    const bar = (label: string, s: Sums) => ({
      label, total: amount(s), more: [`Rate: ${s.rate === null ? "—" : privacy ? "₹••••" : `₹${Number(s.rate).toFixed(2)}`}`],
    });
    const inside = (group: { people: Answer["sent"]["people"] }, id: string) => group.people.find((p) => idOf(p) === id)?.sums;
    const byPerson = (groups: { people: Answer["sent"]["people"] }[]): Stack[] =>
      people.map((p, i) => ({
        name: p.label,
        values: groups.map((g) => amount(inside(g, idOf(p)))),
        colour: (t) => (people.length > 1 ? colours[i] : t.main),
      }));
    const options = { currency, privacy };
    if (by === "type") return stacks(kinds.map((k) => bar(KIND[k.kind], k.total)), byPerson(kinds), options);
    if (by === "year") return stacks(years.map((y) => bar(y.fy, y.total)), byPerson(years), options);
    const eachYear = years.map((y, i): Stack => ({
      name: y.fy,
      values: people.map((p) => amount(inside(y, idOf(p)))),
      colour: (t) => t.main,
      // One colour, stronger towards now: years have an order, people don't.
      strength: years.length === 1 ? 1 : 0.3 + (0.7 * i) / (years.length - 1),
    }));
    return stacks(people.map((p) => bar(p.label, p.sums)), eachYear, options);
  }, [by, years, people, kinds, colours, currency, privacy]);

  const transfersOf = (part: Part) =>
    transfers.filter((t) => t.fy === part.fy && t.kind === part.kind && idOf(t) === idOf(part));
  const row = (key: string, label: string, sums: Sums, keep: (p: Part) => boolean, nameOf: (p: Part) => React.ReactNode) => ({
    key, label, cells: cells(sums, privacy),
    detail: () => (
      <div className="-mr-1.5 sm:-mr-3 space-y-3">
        <More of={sums} extra={sums} privacy={privacy} />
        <Parts parts={by === "type" ? parts.filter(keep).sort((a, b) => placeOf(a) - placeOf(b)) : parts.filter(keep)} nameOf={nameOf} transfersOf={transfersOf} token={refreshToken} privacy={privacy} />
      </div>
    ),
  });
  const placeOf = (p: Part) => people.findIndex((who) => idOf(who) === idOf(p));
  const person = (p: Part) => <><Dot colour={colourOf(idOf(p))} />{p.label}</>;
  const rows = {
    year: () => years.filter((y) => y.total.count > 0).map((y) =>
      row(y.fy, yearName(y.fy), y.total, (p) => p.fy === y.fy, (p) => (family ? <>{person(p)} · {KIND[p.kind]}</> : KIND[p.kind]))),
    person: () => people.map((who) =>
      row(idOf(who), who.label, who.sums, (p) => idOf(p) === idOf(who), (p) => `${yearName(p.fy)} · ${KIND[p.kind]}`)),
    type: () => kinds.map((k) =>
      row(k.kind, KIND[k.kind], k.total, (p) => p.kind === k.kind, (p) => (family ? <>{person(p)} · {yearName(p.fy)}</> : yearName(p.fy)))),
  }[by]();

  const { total } = sent;
  const brokers = [...new Set(transfers.filter((t) => t.direction === "in").map((t) => t.broker))];
  const rupees = <Own value={total.withdrawn} privacy={privacy} />;
  const dollars = <Own value={total.dollars} privacy={privacy} currency="USD" decimals={2} />;
  const reached = {
    name: `Reached ${brokers.length === 1 ? brokers[0] : "the broker"}`,
    value: dollars,
    note: total.received !== null && <><Own value={total.received} privacy={privacy} /> after TCS and GST</>,
  };
  const withdrawn = { name: "Withdrawn from bank", value: rupees };
  const [first, second] = currency === "USD" ? [reached, withdrawn] : [withdrawn, reached];
  const counts = [["TCS", total.tcs_unknown], ["GST", total.gst_unknown], ["Dollars", total.dollars_unknown]] as const;
  const unknown = [...new Set(counts.map(([, n]) => n))].filter((n) => n > 0).map((n) =>
    `${counts.filter(([, own]) => own === n).map(([name]) => name).join(" and ")} not known for ${several(n, "transfer")}`);
  return (
    <>
      <ViewCard
        name={NAME}
        about={ABOUT}
        top={{ ...first, facts: [second, { name: "Average rate", value: <Own value={total.rate} privacy={privacy} decimals={2} /> }] }}
        choices={<Choice label="Group money sent by" value={by} onChange={setBy} items={groupings.map((g) => [g, { year: "Year", person: "Person", type: "Type" }[g]] as const)} />}
        range={report}
      >
        {total.count === 0 ? (
          <p className="text-sm text-ink-muted">Nothing was sent in this period.</p>
        ) : (
          <Drawing build={build} summary={`Bar chart of money sent to the US account by ${by}. The table below has every figure.`} />
        )}
      </ViewCard>
      {unknown.length > 0 && (
        <Incomplete>{unknown.join(" · ")}</Incomplete>
      )}
      {total.count > 0 && (
        <GroupTable key={by} name={NAME} columns={[{ year: "Year", person: "Person", type: "Type" }[by], ...COLUMNS]} rows={rows} total={cells(total, privacy)} />
      )}
      {transfers.some((t) => t.estimated) && (
        <p className="text-sm text-ink-muted">SIP is estimated: equal amounts sent at regular dates.</p>
      )}
      {returned.total.count > 0 && (
        <GroupTable
          name="Sent back to the bank"
          columns={["Sent back", ...BACK_COLUMNS]}
          rows={[{
            key: "back", label: several(returned.total.count, "withdrawal"), cells: backCells(returned.total, privacy),
            detail: () => <Transfers of={transfers.filter((t) => t.direction === "out")} named={family} back token={refreshToken} privacy={privacy} />,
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
