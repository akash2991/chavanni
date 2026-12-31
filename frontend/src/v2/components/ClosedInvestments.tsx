import React from "react";
import type { components } from "../../api/schema";
import { Badge } from "../../components/ui";
import { formatDayMonth } from "../../lib/istDate";
import { useLoaded, type ScopedReport } from "../hooks/useLoaded";
import { useRemembered } from "../hooks/useRemembered";
import { heldFor } from "../lib/heldFor";
import { ShortMoney } from "./money/ShortMoney";
import { beforeCharges } from "./RealizedMoney";
import { Choice, DetailTable, GroupTable, Incomplete, several, StockView, ViewCard, type Column } from "./stockMoney/StockView";

type Answer = components["schemas"]["ClosedInvestmentsResponse"];
type Row = components["schemas"]["ClosedInvestmentDto"];
type Total = components["schemas"]["ClosedTotalDto"];
type Return = Pick<Row, "held_days" | "xirr_pct" | "xirr_annualised" | "no_growth">;
type Show = "all" | "profit" | "loss";

const NAME = "Closed investments";
/** Always with the year, also this one: a range like "10 Jan 2024 to 10 Jan" is hard to read. */
const dayWithYear = (day: string) => formatDayMonth(day, new Date(0));
const WIDE = "max-sm:hidden";
const COLUMNS: Column[] = [{ name: "Put in", className: WIDE }, { name: "Came back", className: WIDE }, "Profit or loss"];
const SHOW = [["all", "All"], ["profit", "Profit"], ["loss", "Loss"]] as const;
const ABOUT = [
  "Everything you have fully sold, redeemed or let mature. Something you still hold a part of isn't here.",
  "Came back is sales, withdrawals, dividends and interest, before income tax. Charges are taken off where your files give them.",
  "The time is the days it was held; for a type, the days any of it was. The yearly rate (XIRR) of a type is of all its payments together.",
  "It isn't added to net worth again: that money is already in your bank balance or in what you bought with it.",
];

const Profit: React.FC<{ value: string | null; pct?: string | null; privacy: boolean }> = ({ value, pct, privacy }) => (
  <ShortMoney value={value} pct={pct} privacy={privacy} signed reach />
);

/** How long the money was in and what it made a year; marked when that was next to nothing. */
const TimeIn: React.FC<{ of: Return; why: string | null }> = ({ of, why }) => {
  if (of.held_days === null) return why && <span className="text-warning">Time and rate: — {why}</span>;
  const held = heldFor(of.held_days);
  const rate = of.xirr_pct === null ? "—" : `${of.xirr_pct.replace("-", "−")}%`;
  return (
    <>
      {of.no_growth ? <Badge tone="warning">No growth for {held}</Badge> : held}
      {` · ${rate}${of.xirr_annualised && of.xirr_pct !== null ? " a year" : ""}`}
    </>
  );
};
const whyOf = (t: Total) =>
  t.undated.length === 0 ? null : `not known for ${t.undated.length === 1 ? t.undated[0] : `${t.undated.length} investments`}`;

const Made: React.FC<{ value: string | null; of: Return & Pick<Row, "profit_pct">; why: string | null; privacy: boolean }> = ({
  value, of, why, privacy,
}) => (
  <>
    <Profit value={value} pct={of.profit_pct} privacy={privacy} />
    <div className="ml-auto max-w-64 text-xs font-normal whitespace-normal text-ink-muted"><TimeIn of={of} why={why} /></div>
  </>
);

const wanted = (row: Row, show: Show) =>
  show === "all" || (row.profit !== null && (show === "profit" ? Number(row.profit) >= 0 : Number(row.profit) < 0));

const Closed: React.FC<{ data: Answer; family: boolean; privacy: boolean }> = ({ data, family, privacy }) => {
  const [show, setShow] = useRemembered<Show>("closed_show", SHOW.map(([v]) => v), "all");
  const { total } = data;
  const groups = { all: data.groups, profit: data.profit_groups, loss: data.loss_groups }[show];
  if (total.count === 0) return <p className="text-sm text-ink-muted">Nothing closed yet.</p>;
  const amount = (value: string | null) => <ShortMoney value={value} privacy={privacy} />;
  const detail = (rows: Row[]) => (
    <DetailTable
      name="Investments"
      columns={["Investment", ...COLUMNS]}
      rows={rows.map((r) => ({
        key: `${r.instrument_id}-${r.pan_id}`,
        label: r.name,
        note: [family && r.label, `${dayWithYear(r.opened_on)} to ${dayWithYear(r.closed_on)}`, r.before_charges && "before charges"]
          .filter(Boolean)
          .join(" · "),
        cells: [amount(r.put_in), amount(r.came_back), <Made key="profit" value={r.profit} of={r} why={null} privacy={privacy} />],
        under: r.undated_reason ? (
          <span className="text-warning">{r.reason ? "Not known" : "Time and rate not known"}: {r.undated_reason}.</span>
        ) : undefined,
      }))}
    />
  );
  return (
    <>
      <ViewCard
        name={NAME}
        about={ABOUT}
        top={{
          name: "Profit or loss on what you closed",
          value: <Profit value={total.profit} pct={total.profit_pct} privacy={privacy} />,
          note: <>{several(total.count, "investment")} · <TimeIn of={total} why={whyOf(total)} /></>,
          facts: [
            { name: "Put in", value: amount(total.put_in) },
            { name: "Came back", value: amount(total.came_back) },
          ],
        }}
        choices={<Choice label="Show" value={show} onChange={setShow} items={SHOW} />}
      />
      {total.unknown_count > 0 && (
        <Incomplete>{several(total.unknown_count, "investment")} left out of the totals: an amount isn&apos;t known.</Incomplete>
      )}
      <GroupTable
        key={show}
        name={NAME}
        columns={["Type", ...COLUMNS]}
        rows={groups.map((g) => {
          const rows = data.rows.filter((r) => r.group === g.id && wanted(r, show));
          return {
            key: g.id,
            label: `${g.label} (${g.count})`,
            note: beforeCharges(g.before_charges_count, g.count, "investment"),
            cells: [amount(g.put_in), amount(g.came_back), <Made key="profit" value={g.profit} of={g} why={whyOf(g)} privacy={privacy} />],
            detail: () => detail(rows),
          };
        })}
      />
    </>
  );
};

/** What is fully sold, redeemed or matured, by type, with what each made or lost. */
export const ClosedInvestments: React.FC<{ bucket: string; panId: string; refreshToken: unknown; privacy: boolean }> = ({
  bucket, panId, refreshToken, privacy,
}) => {
  const scope = new URLSearchParams({ bucket });
  if (panId) scope.set("pan_id", panId);
  const report: ScopedReport<Answer> = useLoaded<Answer>(`/api/closed-investments?${scope}`, refreshToken);
  return (
    <StockView name={NAME} report={report}>
      {(data) => <Closed data={data} family={!panId} privacy={privacy} />}
    </StockView>
  );
};
