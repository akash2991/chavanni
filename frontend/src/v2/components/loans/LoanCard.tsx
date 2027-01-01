import React from "react";
import { InfoTip } from "../../../components/common/InfoTip";
import { Money } from "../../../components/money/Money";
import { Button } from "../../../components/ui";
import { formatDayMonth } from "../../../lib/istDate";
import { Fact, FigureCard } from "../FigureCard";
import { count, HIDDEN } from "../bank/bankText";
import { PaidBar } from "./PaidBar";
import { monthLabel } from "../bank/bankShared";
import { RepaymentChart } from "./RepaymentChart";
import { basis, borrowersText, earlierRates, kindAndLender, loanTitle, type Loan } from "./loanText";

export type LoanTask = "edit" | "balance" | "payments";

export const LoanCard: React.FC<{
  loan: Loan;
  /** The name of the property it paid for. */
  home?: string;
  privacy: boolean;
  /** One person's part is shown, not the whole loan. */
  onePerson: boolean;
  onTask: (task: LoanTask) => void;
}> = ({ loan, home, privacy, onePerson, onTask }) => {
  const title = loanTitle(loan, privacy);
  const plan = loan.repayment;
  const moved = plan?.first_ends_on && plan.months_later ? plan.first_ends_on : null;
  const button = (task: LoanTask, text: string, hidden = false) => (
    <Button
      size="sm"
      variant="link"
      aria-label={`${text}: ${title}`}
      disabled={hidden}
      title={hidden ? HIDDEN : undefined}
      onClick={() => onTask(task)}
    >
      {text}
    </Button>
  );
  return (
    <FigureCard
      strong
      label={title}
      title={loan.purpose ?? undefined}
      className="h-full"
      figure={
        <div className="text-2xl font-semibold tabular-nums">
          <Money value={loan.owed_here} privacy={privacy} />
        </div>
      }
      footer={
        <div className="flex flex-wrap justify-center gap-x-5">
          {button("payments", "Payments")}
          {button("balance", "Balance", privacy)}
          {button("edit", "Edit", privacy)}
        </div>
      }
    >
      <div className="space-y-2 text-sm">
        {loan.purpose && <p className="font-semibold">{kindAndLender(loan, privacy)}</p>}
        <p className="flex flex-wrap items-center gap-x-2 text-ink-muted">
          {loan.owed === null ? "Not counted in net worth yet" : `${loan.lent_here ? "Lent" : "Owed"} · ${basis(loan)}`}
          {loan.owed !== null && loan.explanation && (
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
        {loan.owed === null && (
          <Button size="sm" disabled={privacy} title={privacy ? HIDDEN : undefined} onClick={() => onTask("edit")}>
            Add the loan statement
          </Button>
        )}
        {plan ? (
          <PaidBar paidName="Principal repaid" paid={plan.principal_repaid} left={loan.owed} pct={plan.principal_pct} privacy={privacy} />
        ) : (
          <PaidBar
            paidName={loan.paid_count > 0 ? `Paid, ${count(loan.paid_count, "payment")}` : "Paid, none linked"}
            paid={loan.paid_count > 0 ? loan.paid : null}
            left={loan.owed}
            pct={loan.paid_pct}
            privacy={privacy}
          />
        )}
        <dl className="grid grid-cols-2 gap-x-4 gap-y-2">
          <Fact name={loan.start_date ? `Borrowed ${formatDayMonth(loan.start_date)}` : "Borrowed"}>
            <Money value={loan.amount} privacy={privacy} />
            {loan.received && (
              <span className="block text-ink-muted">
                {loan.received === loan.amount ? "" : <><Money value={loan.received} privacy={privacy} /> </>}
                in the bank, {count(loan.received_count, "payment")}
              </span>
            )}
          </Fact>
          <Fact name="Interest">
            {loan.rate === null ? "—" : `${Number(loan.rate)}% a year`}
            {loan.rates.length > 1 && <span className="block text-ink-muted">was {earlierRates(loan)}</span>}
          </Fact>
          {plan && (
            <Fact name="Interest paid so far">
              <Money value={plan.interest_paid} privacy={privacy} />
            </Fact>
          )}
          <Fact name="EMI">
            <Money value={loan.emi} privacy={privacy} />
          </Fact>
          <Fact wide={moved !== null} name={plan?.ends_on ? "Ends, estimated" : "Ends"}>
            {loan.ends_on ? (plan?.ends_on ? monthLabel(loan.ends_on.slice(0, 7)) : formatDayMonth(loan.ends_on)) : "—"}
            {moved && (
              <span className="block text-ink-muted">
                was {monthLabel(moved.slice(0, 7))}, {count(Math.abs(plan!.months_later!), "month")} {plan!.months_later! > 0 ? "earlier" : "later"}
              </span>
            )}
          </Fact>
        </dl>
        {plan && <RepaymentChart loan={loan} of={plan} title={title} privacy={privacy} />}
        <p className="text-ink-muted">
          {home && `For ${home} · `}
          {borrowersText(loan)}
        </p>
        {(loan.store || loan.price) && (
          <p className="break-words text-ink-muted">
            {loan.store && `${loan.store} · `}Price <Money value={loan.price} privacy={privacy} />
          </p>
        )}
        {loan.note && <p className="break-words">{privacy ? HIDDEN : loan.note}</p>}
      </div>
    </FigureCard>
  );
};
