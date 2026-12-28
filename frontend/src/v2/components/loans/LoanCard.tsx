import React from "react";
import { InfoTip } from "../../../components/common/InfoTip";
import { Money } from "../../../components/money/Money";
import { formatDayMonth } from "../../../lib/istDate";
import { Fact, FigureCard } from "../FigureCard";
import { count, HIDDEN } from "../bank/bankText";
import { basis, loanTitle, type Loan, type LoanProperty } from "./loanText";

const Home: React.FC<{ home: LoanProperty; privacy: boolean }> = ({ home, privacy }) => (
  <div className="border-t border-rule pt-2">
    <dl className="grid grid-cols-2 gap-x-4">
      <Fact name={home.name}>
        <Money value={home.value} privacy={privacy} />
      </Fact>
      <Fact name="Home equity">
        <span className="font-semibold">
          <Money value={home.equity} privacy={privacy} />
        </span>
      </Fact>
    </dl>
    <p className="text-xs text-ink-muted">
      {home.value_date
        ? `${home.at_purchase_price ? "Purchase price" : "Value entered"}, ${formatDayMonth(home.value_date)}`
        : "Add the property's value in Holdings"}
    </p>
  </div>
);

export const LoanCard: React.FC<{
  loan: Loan;
  home?: LoanProperty;
  privacy: boolean;
  /** One person's part is shown, not the whole loan. */
  onePerson: boolean;
}> = ({ loan, home, privacy, onePerson }) => {
  const title = loanTitle(loan, privacy);
  return (
    <FigureCard
      strong
      label={title}
      className="h-full"
      figure={
        <div className="text-2xl font-semibold tabular-nums">
          <Money value={loan.owed_here} privacy={privacy} />
        </div>
      }
    >
      <div className="space-y-2 text-sm">
        <p className="flex flex-wrap items-center gap-x-2 text-ink-muted">
          {loan.lent_here ? "Lent" : "Owed"} · {basis(loan)}
          {loan.explanation && (
            <InfoTip label="Estimated" ariaLabel={`${title}: why it is estimated`} explanation={loan.explanation}>
              <span className="font-label text-2xs font-semibold label-case tracking-wider text-highlight underline decoration-highlight decoration-dotted underline-offset-2">
                Estimated
              </span>
            </InfoTip>
          )}
        </p>
        {onePerson && loan.owed_here !== loan.owed && (
          <p className="text-ink-muted">
            Of <Money value={loan.owed} privacy={privacy} /> in all
          </p>
        )}
        {loan.in_family && !onePerson && (
          <p className="text-ink-muted">Inside the family, so not taken off its net worth</p>
        )}
        <dl className="grid grid-cols-2 gap-x-4 gap-y-2">
          <Fact name={`Borrowed ${formatDayMonth(loan.start_date)}`}>
            <Money value={loan.amount} privacy={privacy} />
          </Fact>
          <Fact name="Interest">{loan.rate === null ? "—" : `${Number(loan.rate)}% a year`}</Fact>
          <Fact name="EMI">
            <Money value={loan.emi} privacy={privacy} />
          </Fact>
          <Fact name={loan.paid_count > 0 ? `Paid, ${count(loan.paid_count, "payment")}` : "Paid"}>
            {loan.paid_count > 0 ? <Money value={loan.paid} privacy={privacy} /> : "None linked"}
          </Fact>
        </dl>
        <p className="text-ink-muted">
          {loan.borrowers.map((b) => (loan.borrowers.length > 1 ? `${b.label} ${b.share}%` : b.label)).join(", ")}
        </p>
        {loan.note && <p className="break-words">{privacy ? HIDDEN : loan.note}</p>}
        {home && <Home home={home} privacy={privacy} />}
      </div>
    </FigureCard>
  );
};
