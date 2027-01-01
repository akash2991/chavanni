import React from "react";
import { Money } from "../../../components/money/Money";
import { Button, Card } from "../../../components/ui";
import { formatDayMonth } from "../../../lib/istDate";
import { Fact } from "../FigureCard";
import { count, HIDDEN } from "../bank/bankText";
import type { LoanTask } from "./LoanCard";
import { beganText, borrowersText, kindAndLender, loanTitle, type Loan } from "./loanText";

/** Where what was paid in all comes from. The bank can show only a part of it. */
function paidFrom(loan: Loan): string {
  if (loan.paid_in_all_from === null) return "";
  if (loan.paid_in_all_from === "emi") return "EMI × months, not from the bank";
  const inBank = loan.paid_count - loan.said_count;
  const from = [inBank > 0 && `${count(inBank, "payment")} in the bank`, loan.said_count > 0 && `${loan.said_count} you said`];
  return `${from.filter(Boolean).join(", ")}${loan.paid_in_all_complete ? "" : ", maybe not all"}`;
}

/** Such as "about Oct 2024 to 5 Mar 2025". */
function daysText(loan: Loan): string {
  const began = beganText(loan);
  const ended = loan.closed_on ?? loan.owed_as_of;
  const closed = ended && formatDayMonth(ended);
  return began || closed ? `${began ?? "—"} to ${closed ?? "—"}` : "—";
}

/** Text under a figure. */
const Under: React.FC<{ children: React.ReactNode }> = ({ children }) => (
  <span className="block text-xs text-ink-muted">{children}</span>
);

/** Finished loans, one row each: what each was for, what it cost and when, as far as that is known. */
export const ClosedLoans: React.FC<{
  loans: Loan[];
  privacy: boolean;
  onTask: (task: LoanTask, id: number) => void;
}> = ({ loans, privacy, onTask }) => (
  <Card className="min-w-0">
    <ul aria-label="Closed loans" className="divide-y divide-rule">
      {loans.map((loan) => {
        const title = loanTitle(loan, privacy);
        const from = paidFrom(loan);
        return (
          <li key={loan.id}>
            <div
              role="group"
              aria-label={title}
              className="space-y-2 p-3 text-sm lg:flex lg:items-start lg:gap-4 lg:space-y-0"
            >
              <div className="min-w-0 lg:flex-1">
                <p className="break-words font-semibold">{loan.purpose ?? kindAndLender(loan, privacy)}</p>
                <p className="break-words text-ink-muted">
                  {loan.purpose && `${kindAndLender(loan, privacy)} · `}
                  {loan.store && `${loan.store} · `}
                  {borrowersText(loan)}
                </p>
                {loan.note && <p className="break-words">{privacy ? HIDDEN : loan.note}</p>}
              </div>
              <dl className="grid grid-cols-2 gap-x-4 gap-y-2 lg:w-[62%] lg:grid-cols-4">
                <Fact name="EMI × months">
                  {loan.emi === null && loan.term_months === null ? (
                    "—"
                  ) : (
                    <>
                      <Money value={loan.emi} privacy={privacy} /> × {loan.term_months ?? "—"}
                    </>
                  )}
                </Fact>
                <Fact name="Paid in all">
                  <Money value={loan.paid_in_all} privacy={privacy} />
                  {from && <Under>{from}</Under>}
                  {loan.interest_paid !== null && (
                    <Under>
                      {Number(loan.interest_paid) === 0 ? "No interest" : <><Money value={loan.interest_paid} privacy={privacy} /> of it interest</>}
                    </Under>
                  )}
                </Fact>
                <Fact name={loan.price !== null && loan.amount === null ? "Price" : "Borrowed"}>
                  <Money value={loan.amount ?? loan.price} privacy={privacy} />
                  {loan.received && <Under>{count(loan.received_count, "payment")} in the bank</Under>}
                  {loan.price !== null && loan.amount !== null && (
                    <Under>
                      Price <Money value={loan.price} privacy={privacy} />
                    </Under>
                  )}
                  {loan.down_payment !== null && (
                    <Under>
                      Down payment <Money value={loan.down_payment} privacy={privacy} />
                      {!loan.down_payment_certain && ", not certain"}
                    </Under>
                  )}
                </Fact>
                <Fact name="From and to">{daysText(loan)}</Fact>
              </dl>
              <div className="flex gap-x-4 gap-y-2 lg:flex-col lg:items-end">
                <Button size="sm" variant="link" aria-label={`Payments: ${title}`} onClick={() => onTask("payments", loan.id)}>
                  Payments
                </Button>
                <Button
                  size="sm"
                  variant="link"
                  aria-label={`Edit: ${title}`}
                  disabled={privacy}
                  title={privacy ? HIDDEN : undefined}
                  onClick={() => onTask("edit", loan.id)}
                >
                  Edit
                </Button>
              </div>
            </div>
          </li>
        );
      })}
    </ul>
  </Card>
);
