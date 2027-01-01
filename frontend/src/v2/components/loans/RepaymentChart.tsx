import React, { useState } from "react";
import { Money } from "../../../components/money/Money";
import { Button } from "../../../components/ui";
import type { Loan, Repayment } from "./loanText";
import "./repaymentChart.css";

const PARTS = [
  { key: "principal", name: "Principal" },
  { key: "interest", name: "Interest" },
] as const;

const totalOf = (y: Repayment["years"][number]) =>
  Number(y.principal) + Number(y.interest) + Number(y.planned_principal) + Number(y.planned_interest);

/** The rates that began in a year, such as "7.8%". The first one began with the loan, so it is no change. */
const changesIn = (loan: Loan, year: number) =>
  loan.rates.slice(1).filter((r) => r.since.startsWith(`${year}-`)).map((r) => `${Number(r.rate)}%`);

/** What each year's payments are, interest on principal: paid solid, planned pale. A mark is a change of the rate. */
export const RepaymentChart: React.FC<{ loan: Loan; of: Repayment; title: string; privacy: boolean }> = ({
  loan, of, title, privacy,
}) => {
  const [asTable, setAsTable] = useState(false);
  const { years } = of;
  if (years.length === 0) return null;
  const most = Math.max(...years.map(totalOf));
  const changed = loan.rates.length > 1;
  const first = years[0].year;
  const last = years[years.length - 1].year;
  const other = asTable ? "Show as chart" : "Show as table";
  return (
    <div className="space-y-1.5">
      <div className="flex flex-wrap items-baseline justify-between gap-x-3">
        <h3 className="text-sm font-semibold">Paid each year</h3>
        <Button size="sm" variant="link" aria-label={`${other}: ${title}`} onClick={() => setAsTable((v) => !v)}>
          {other}
        </Button>
      </div>
      {asTable ? (
        <div className="max-h-64 overflow-auto" tabIndex={0} role="region" aria-label={`Paid each year: ${title}`}>
          <table className="w-full text-right text-xs tabular-nums">
            <thead>
              <tr className="text-ink-muted">
                <th scope="col" className="py-1 text-left font-semibold">Year</th>
                {PARTS.map((p) => <th key={p.key} scope="col" className="py-1 pl-2 font-semibold">{p.name}</th>)}
              </tr>
            </thead>
            <tbody>
              {years.map((y) => (
                <tr key={y.year} className="border-t border-rule align-top">
                  <th scope="row" className="py-1 text-left font-normal">
                    {y.year}
                    {changesIn(loan, y.year).map((r) => <span key={r} className="block text-ink-muted">Rate {r}</span>)}
                  </th>
                  {PARTS.map(({ key }) => (
                    <td key={key} className="py-1 pl-2">
                      {Number(y[key]) > 0 && <span className="block"><Money value={y[key]} privacy={privacy} /></span>}
                      {Number(y[`planned_${key}`]) > 0 && (
                        <span className="block text-ink-muted">plan <Money value={y[`planned_${key}`]} privacy={privacy} /></span>
                      )}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div
          role="img"
          aria-label={`Payments each year from ${first} to ${last}, divided into principal and interest. The interest part shrinks over the years.`}
        >
          <div className="v2-repay">
            {years.map((y) => (
              <div key={y.year} className="v2-repay-year" title={`${y.year}${changesIn(loan, y.year).map((r) => ` · rate ${r}`).join("")}`}>
                <span className="v2-repay-mark" data-changed={changesIn(loan, y.year).length > 0 || undefined} />
                <span className="v2-repay-bar" style={{ height: `${(totalOf(y) / most) * 100}%` }}>
                  <span className="v2-repay-interest" data-planned style={{ flexGrow: Number(y.planned_interest) }} />
                  <span className="v2-repay-interest" style={{ flexGrow: Number(y.interest) }} />
                  <span className="v2-repay-principal" data-planned style={{ flexGrow: Number(y.planned_principal) }} />
                  <span className="v2-repay-principal" style={{ flexGrow: Number(y.principal) }} />
                </span>
              </div>
            ))}
          </div>
          <div className="flex justify-between text-xs text-ink-muted tabular-nums"><span>{first}</span><span>{last}</span></div>
        </div>
      )}
      {!asTable && (
        <ul aria-label="What the colours mean" className="flex flex-wrap gap-x-3 gap-y-1 text-xs text-ink-muted">
          <li className="v2-repay-key"><span aria-hidden className="v2-repay-principal" />Principal</li>
          <li className="v2-repay-key"><span aria-hidden className="v2-repay-interest" />Interest</li>
          <li className="v2-repay-key"><span aria-hidden className="v2-repay-principal" data-planned />Planned, an estimate</li>
          {changed && <li className="v2-repay-key"><span aria-hidden className="v2-repay-mark" data-changed />Rate changed</li>}
        </ul>
      )}
    </div>
  );
};
