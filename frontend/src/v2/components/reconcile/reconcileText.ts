import type { components } from "../../../api/schema";
import { digitsHidden } from "../bank/bankText";

export type Reconcile = components["schemas"]["BankReconcileResponse"];
export type Item = Reconcile["items"][number];
export type Group = Reconcile["groups"][number];
export type Loop = Reconcile["loops"][number];
type Tone = "gain" | "warning" | "neutral";

/** Why something is open, and the one thing that settles it. In the order they are shown. */
export const CAUSES: { cause: Group["cause"]; title: string; fix: string }[] = [
  { cause: "not_in_records", title: "Missing from your records", fix: "Import the statement that has it, or add it." },
  { cause: "several_fit", title: "More than one could fit", fix: "Link the right ones, or import the fund that is missing." },
  { cause: "other_payer", title: "Perhaps paid by another member", fix: "The amount fits, but nothing proves it. Link it if it's right." },
  { cause: "no_bank_payment", title: "No payment in the bank", fix: "It may have used an account that isn't here." },
  { cause: "amount_differs", title: "Amounts differ a little", fix: "Link them if they belong together." },
  { cause: "exchange_rate", title: "Same dollars, another rate", fix: "The dollars agree. Each side counts rupees at its own rate." },
  { cause: "tiny_credit", title: "A few rupees back", fix: "Too small to be a sale." },
];

export function groupTitle(g: Group, privacy: boolean): string {
  if (g.provider === "Deposits and savings schemes") {
    return g.name ? `Deposit ${digitsHidden(g.name, privacy)}` : "Deposits without a number";
  }
  return g.name ? `${g.name} funds` : g.provider;
}

export const STATUS: Record<Item["status"], { label: string; tone: Tone }> = {
  matched: { label: "Matched", tone: "gain" },
  matched_family: { label: "Matched, paid by another member", tone: "gain" },
  ambiguous: { label: "More than one could fit", tone: "warning" },
  no_payment: { label: "No bank payment", tone: "warning" },
  no_investment: { label: "Not in your records", tone: "warning" },
  not_checkable: { label: "Statement missing", tone: "neutral" },
};

export const STATE: Record<Loop["state"], { label: string; tone: Tone }> = {
  closed: { label: "Closed", tone: "gain" },
  open: { label: "To look at", tone: "warning" },
  partly_checked: { label: "Statement missing", tone: "neutral" },
};
