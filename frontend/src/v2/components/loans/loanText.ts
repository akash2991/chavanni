import type { components } from "../../../api/schema";
import { formatDayMonth } from "../../../lib/istDate";
import { payeeText } from "../bank/bankText";

export type Loans = components["schemas"]["LoansResponse"];
export type Loan = Loans["loans"][number];
export type LoanProperty = Loans["properties"][number];

export const KINDS: Record<Loan["kind"], string> = {
  home: "Home loan",
  car: "Car loan",
  family: "Family loan",
  other: "Loan",
};

/** Such as "Home loan, Sample Bank". A lender outside the family can be a private person. */
export const loanTitle = (loan: Loan, privacy: boolean) =>
  `${KINDS[loan.kind]}, ${payeeText(loan.lender, privacy && loan.kind === "family" && !loan.in_family)}`;

/** What the amount owed rests on, in a few words. */
export function basis(loan: Loan): string {
  const day = loan.owed_as_of ? formatDayMonth(loan.owed_as_of) : "";
  return {
    statement: `Loan statement of ${day}`,
    worked_out: `Up to ${day}`,
    repaid: loan.paid_count > 0 ? "Amount borrowed less repayments" : "Amount borrowed",
    borrowed: "Amount borrowed",
    closed: `Closed on ${day}`,
    unknown: "Not known",
  }[loan.how];
}
