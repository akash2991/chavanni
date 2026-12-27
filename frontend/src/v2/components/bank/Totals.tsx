import React from "react";
import { Rupees } from "../../../components/bank/bankShared";
import { Card } from "../../../components/ui";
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

const Figure: React.FC<{ label: string; value: string; privacy: boolean; children?: React.ReactNode }> = ({
  label, value, privacy, children,
}) => (
  <Card className="min-w-0 space-y-0.5 p-4">
    <div className="cv-eyebrow">{label}</div>
    <div className="text-2xl font-semibold tabular-nums">
      <Rupees value={value} privacy={privacy} whole />
    </div>
    {children && <div className="text-sm text-ink-muted">{children}</div>}
  </Card>
);

const some = (value: string) => Number(value) !== 0;

/** Each thing that isn't income or spending, as part of one sentence. */
function leftOut(t: BankOverview["totals"], privacy: boolean): React.ReactNode[] {
  const money = (value: string) => <Rupees value={value} privacy={privacy} whole />;
  const parts: React.ReactNode[] = [];
  if (some(t.invested)) parts.push(<>{money(t.invested)} put into investments</>);
  if (some(t.sold)) parts.push(<>{money(t.sold)} taken out of investments</>);
  if (some(t.family_out) || some(t.family_in)) {
    parts.push(<>family transfers of {money(t.family_out)} out and {money(t.family_in)} in</>);
  }
  if (some(t.reversed_out) || some(t.reversed_in)) {
    parts.push(<>payments that came back, {money(t.reversed_out)} out and {money(t.reversed_in)} in</>);
  }
  return parts;
}

export const Totals: React.FC<{ data: BankOverview; privacy: boolean }> = ({ data, privacy }) => {
  const { totals: t, comparison: c, period } = data;
  const parts = leftOut(t, privacy);
  const than = c ? dayRange(c.before_start, c.before_end) : undefined;
  const names = (labels: string[]) => digitsHidden(labels.join(", "), privacy);
  return (
    <section aria-label="Totals" className="space-y-2">
      <div className="cv-stats grid grid-cols-1 gap-3 sm:grid-cols-3">
        <Figure label="Money in" value={t.income} privacy={privacy}>
          {c && <Change value={c.income_change} than={than} privacy={privacy} />}
        </Figure>
        <Figure label="Money out" value={t.spending} privacy={privacy}>
          {c && <Change value={c.spending_change} than={than} privacy={privacy} />}
        </Figure>
        <Figure label="Difference" value={t.left_over} privacy={privacy}>
          Money in less money out
        </Figure>
      </div>
      <p className="text-base">
        {parts.length > 0 ? (
          <>
            Left out:{" "}
            {parts.map((part, i) => (
              <React.Fragment key={i}>
                {i > 0 && (i === parts.length - 1 ? " and " : ", ")}
                {part}
              </React.Fragment>
            ))}
            . With them, bank balances changed by <Rupees value={t.balance_change} privacy={privacy} whole />.
          </>
        ) : (
          "Nothing is left out: there were no investments or family transfers."
        )}
      </p>
      {period.missing.length > 0 && period.start && (
        <p className="text-sm text-warning">
          Totals may be too low: {names(period.missing)} {period.missing.length === 1 ? "has" : "have"} no
          statement for some of these days.
        </p>
      )}
      {c ? (
        (c.left_out.length > 0 || c.end !== period.end) && (
          <p className="text-sm text-ink-muted">
            Changes compare {dayRange(c.start, c.end)} with {than}
            {c.left_out.length > 0 && `, without ${names(c.left_out)}, which ${c.left_out.length === 1 ? "has" : "have"} no statements for both`}.
          </p>
        )
      ) : (
        period.start && (
          <p className="text-sm text-ink-muted">
            Change: — No account has statements for both this period and the one before.
          </p>
        )
      )}
    </section>
  );
};
