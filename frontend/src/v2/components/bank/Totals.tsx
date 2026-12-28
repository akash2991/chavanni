import React from "react";
import { Rupees } from "./bankShared";
import { FigureCard } from "../FigureCard";
import { dayRange, digitsHidden, type BankOverview } from "./bankText";

/** "₹200 more than 1 Mar to 31 Mar", from a change the server worked out. */
export const Change: React.FC<{ value: string; than?: string; privacy: boolean }> = ({ value, than, privacy }) => {
  const same = Number(value) === 0;
  return (
    <>
      {same ? "The same" : (
        <>
          <Rupees value={value.replace("-", "")} privacy={privacy} whole /> {value.startsWith("-") ? "less" : "more"}
        </>
      )}
      {than && ` ${same ? "as" : "than"} ${than}`}
    </>
  );
};

const some = (value: string) => Number(value) !== 0;

const Line: React.FC<{ name: string; dot?: string; strong?: boolean; children: React.ReactNode }> = ({
  name, dot, strong = false, children,
}) => (
  <div className={`flex flex-wrap items-baseline justify-between gap-x-3 ${strong ? "" : "text-sm"}`}>
    <dt className={strong ? "flex items-center gap-1.5 font-semibold" : "text-ink-muted"}>
      {dot && <span aria-hidden className={`size-2 rounded-full ${dot}`} />}
      {name}
    </dt>
    <dd className={`tabular-nums ${strong ? "text-lg font-semibold" : ""}`}>{children}</dd>
  </div>
);

/** What came in and went out in the period, and what moved without being either. */
export const Totals: React.FC<{ data: BankOverview; privacy: boolean }> = ({ data, privacy }) => {
  const { totals: t, comparison: c } = data;
  const than = c ? dayRange(c.before_start, c.before_end) : undefined;
  const money = (value: string) => <Rupees value={value} privacy={privacy} whole />;
  const outAndIn = (out: string, back: string) => (
    <>
      {money(out)} out, {money(back)} in
    </>
  );
  const apart: [string, React.ReactNode][] = [];
  if (some(t.invested)) apart.push(["Put into investments", money(t.invested)]);
  if (some(t.property_paid)) apart.push(["Paid towards property", money(t.property_paid)]);
  if (some(t.insurance_in)) apart.push(["Paid by insurers", money(t.insurance_in)]);
  if (some(t.borrowed)) apart.push(["Borrowed", money(t.borrowed)]);
  if (some(t.repaid)) apart.push(["Loan repayments, with interest", money(t.repaid)]);
  if (some(t.sold)) apart.push(["Taken out of investments", money(t.sold)]);
  if (some(t.family_out) || some(t.family_in)) apart.push(["Family transfers", outAndIn(t.family_out, t.family_in)]);
  if (some(t.reversed_out) || some(t.reversed_in)) {
    apart.push(["Payments that came back", outAndIn(t.reversed_out, t.reversed_in)]);
  }
  return (
    <section aria-label="Totals" className="min-w-0">
      <FigureCard
        strong
        label="Money in less money out"
        className="h-full"
        figure={
          <div className="py-2 font-serif-display text-3xl font-semibold leading-none tracking-tight 2xl:text-4xl">
            {money(t.left_over)}
          </div>
        }
      >
        <dl className="space-y-1">
          <Line name="Money in" dot="bg-gain" strong>{money(t.income)}</Line>
          {c && <Line name="Change"><Change value={c.income_change} than={than} privacy={privacy} /></Line>}
          <Line name="Money out" dot="bg-loss" strong>{money(t.spending)}</Line>
          {c && <Line name="Change"><Change value={c.spending_change} than={than} privacy={privacy} /></Line>}
        </dl>
        {apart.length > 0 && (
          <div className="mt-2 border-t border-rule pt-2">
            <p className="text-sm font-semibold">Not counted above</p>
            <dl className="space-y-0.5">
              {apart.map(([name, value]) => <Line key={name} name={name}>{value}</Line>)}
              <Line name="Change in bank balances, with these">{money(t.balance_change)}</Line>
            </dl>
          </div>
        )}
      </FigureCard>
    </section>
  );
};

/** What the totals are missing, and which days a change compares. */
export const TotalNotes: React.FC<{ data: BankOverview; privacy: boolean }> = ({ data, privacy }) => {
  const { comparison: c, period } = data;
  const names = (labels: string[]) => digitsHidden(labels.join(", "), privacy);
  const compared = c && (c.left_out.length > 0 || c.end !== period.end);
  if (!period.start || (period.missing.length === 0 && c && !compared)) return null;
  return (
    <div className="space-y-1 text-sm">
      {period.missing.length > 0 && (
        <p className="text-warning">
          Totals may be too low: {names(period.missing)} {period.missing.length === 1 ? "has" : "have"} no
          statement for some of these days.
        </p>
      )}
      {c && compared && (
        <p className="text-ink-muted">
          Changes compare {dayRange(c.start, c.end)} with {dayRange(c.before_start, c.before_end)}
          {c.left_out.length > 0 && `, without ${names(c.left_out)}, which ${c.left_out.length === 1 ? "has" : "have"} no statements for both`}.
        </p>
      )}
      {!c && (
        <p className="text-ink-muted">
          Change: — No account has statements for both this period and the one before.
        </p>
      )}
    </div>
  );
};
