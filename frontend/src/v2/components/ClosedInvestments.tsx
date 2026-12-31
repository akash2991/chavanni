import React from "react";
import type { components } from "../../api/schema";
import { formatDayMonth } from "../../lib/istDate";
import { useLoaded, type ScopedReport } from "../hooks/useLoaded";
import { useRemembered } from "../hooks/useRemembered";
import { ShortMoney } from "./money/ShortMoney";
import { beforeCharges } from "./RealizedMoney";
import { Choice, DetailTable, GroupTable, Incomplete, several, StockView, ViewCard, type Column } from "./stockMoney/StockView";

type Answer = components["schemas"]["ClosedInvestmentsResponse"];
type Row = components["schemas"]["ClosedInvestmentDto"];
type Total = components["schemas"]["ClosedTotalDto"];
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
  "It isn't added to net worth again: that money is already in your bank balance or in what you bought with it.",
];

const Profit: React.FC<{ value: string | null; pct?: string | null; privacy: boolean }> = ({ value, pct, privacy }) => (
  <ShortMoney value={value} pct={pct} privacy={privacy} signed reach />
);

const wanted = (row: Row, show: Show) =>
  show === "all" || (row.profit !== null && (show === "profit" ? Number(row.profit) >= 0 : Number(row.profit) < 0));

const Closed: React.FC<{ data: Answer; family: boolean; privacy: boolean }> = ({ data, family, privacy }) => {
  const [show, setShow] = useRemembered<Show>("closed_show", SHOW.map(([v]) => v), "all");
  const { total, groups } = data;
  if (total.count === 0) return <p className="text-sm text-ink-muted">Nothing closed yet.</p>;
  const amount = (value: string | null) => <ShortMoney value={value} privacy={privacy} />;
  const pctOf = (t: Total) => (Number(t.put_in) > 0 ? ((Number(t.profit) / Number(t.put_in)) * 100).toFixed(1) : null);
  const detail = (rows: Row[]) => (
    <DetailTable
      name="Investments"
      columns={["Investment", ...COLUMNS]}
      rows={rows.map((r) => ({
        key: `${r.instrument_id}-${r.pan_id}`,
        label: r.name,
        note: [family && r.label, `${dayWithYear(r.opened_on)} to ${dayWithYear(r.closed_on)}`, r.xirr_pct && `${r.xirr_pct.replace("-", "−")}%${r.xirr_annualised ? " a year" : ""}`, r.before_charges && "before charges"]
          .filter(Boolean)
          .join(" · "),
        cells: [amount(r.put_in), amount(r.came_back), <Profit key="profit" value={r.profit} pct={r.profit_pct} privacy={privacy} />],
        under: r.reason ? <span className="text-warning">Not known: {r.reason}.</span> : undefined,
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
          value: <Profit value={total.profit} pct={pctOf(total)} privacy={privacy} />,
          note: several(total.count, "investment"),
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
        rows={groups.flatMap((g) => {
          const rows = data.rows.filter((r) => r.group === g.id && wanted(r, show));
          if (rows.length === 0) return [];
          const sum = (of: "put_in" | "came_back" | "profit") => rows.reduce((n, r) => n + Number(r[of] ?? 0), 0).toFixed(2);
          const own = show === "all" ? g : { ...g, put_in: sum("put_in"), came_back: sum("came_back"), profit: sum("profit") };
          return [{
            key: g.id,
            label: `${g.label} (${rows.length})`,
            note: beforeCharges(rows.filter((r) => r.before_charges).length, rows.length, "investment"),
            cells: [amount(own.put_in), amount(own.came_back), <Profit key="profit" value={own.profit} pct={pctOf(own)} privacy={privacy} />],
            detail: () => detail(rows),
          }];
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
