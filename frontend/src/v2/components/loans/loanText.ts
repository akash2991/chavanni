import type { components } from "../../../api/schema";
import { formatDayMonth } from "../../../lib/istDate";
import { monthLabel } from "../bank/bankShared";
import { payeeText } from "../bank/bankText";

export type Loans = components["schemas"]["LoansResponse"];
export type Loan = Loans["loans"][number];
export type LoanProperty = Loans["properties"][number];

export const KINDS: Record<Loan["kind"], string> = {
  home: "Home loan",
  car: "Car loan",
  personal: "Personal loan",
  family: "Family loan",
  other: "Loan",
};

/** Such as "Home loan, Sample Bank". A lender outside the family can be a private person. */
export const kindAndLender = (loan: Loan, privacy: boolean) =>
  `${KINDS[loan.kind]}, ${
    loan.lender ? payeeText(loan.lender, privacy && (loan.kind === "family" || loan.kind === "personal") && !loan.in_family) : "lender not known"
  }`;

/** The loan's name where nothing stands under it: what it was for comes first, when that is known. */
export const loanTitle = (loan: Loan, privacy: boolean) =>
  [loan.purpose, kindAndLender(loan, privacy)].filter(Boolean).join(": ");

/** When it began: a day, "about Apr 2025", or null when it isn't known. */
export function beganText(loan: Loan): string | null {
  if (loan.start_date) return formatDayMonth(loan.start_date);
  if (!loan.start_about) return null;
  const isDay = loan.start_about.length > "YYYY-MM".length;
  return `about ${isDay ? formatDayMonth(loan.start_about) : monthLabel(loan.start_about)}`;
}

/** Who owes it, with their shares when there are several. */
export const borrowersText = (loan: Loan) =>
  loan.borrowers.map((b) => (loan.borrowers.length > 1 ? `${b.label} ${b.share}%` : b.label)).join(", ");

/** What the amount owed rests on, in a few words. */
export function basis(loan: Loan): string {
  const day = loan.owed_as_of ? formatDayMonth(loan.owed_as_of) : "";
  return {
    statement: `Loan statement of ${day}`,
    worked_out: `Up to ${day}`,
    repaid: loan.paid_count > 0 ? "Amount borrowed less repayments" : "Amount borrowed",
    borrowed: "Amount borrowed",
    closed: day ? `Closed on ${day}` : "Closed",
    unknown: "Not known",
  }[loan.how];
}
