import type { components } from "../../../api/schema";
import { payeeText } from "../bank/bankText";

export type Insurance = components["schemas"]["InsuranceResponse"];
export type Policy = components["schemas"]["InsurancePolicyDto"];
export type InsuranceRow = components["schemas"]["InsuranceRowDto"];
export type Paper = NonNullable<Policy["paper"]>;
export type Claim = components["schemas"]["InsuranceClaimDto"];
export type ClaimFields = components["schemas"]["ClaimRequest"];
export type ClaimStatus = Claim["status"];
export type InsuranceType = NonNullable<Policy["type"]>;
export type Kind = Exclude<InsuranceRow["what"], "premium">;

export const TYPES: { value: InsuranceType; label: string }[] = [
  { value: "health", label: "Health" },
  { value: "car", label: "Car" },
  { value: "term", label: "Term" },
  { value: "lic", label: "LIC" },
  { value: "other", label: "Other" },
];
export const typeLabel = (type: InsuranceType | null) => TYPES.find((t) => t.value === type)?.label ?? "Needs a type";

export const STATUSES: { value: ClaimStatus; label: string }[] = [
  { value: "sent", label: "Sent" },
  { value: "part_paid", label: "Part paid" },
  { value: "paid", label: "Paid" },
  { value: "refused", label: "Refused" },
];

/** What a payment is, as a filter. Premiums given back are with the premiums. */
export type What = "all" | "premium" | "claim" | "maturity";
export const WHATS: { value: What; label: string }[] = [
  { value: "all", label: "All" },
  { value: "premium", label: "Premiums" },
  { value: "claim", label: "Claims" },
  { value: "maturity", label: "Maturity" },
];
export const fitsWhat = (row: InsuranceRow, what: What) =>
  what === "all" || row.what === what || (what === "premium" && row.what === "premium_refund");

export const KINDS: { value: Kind; label: string }[] = [
  { value: "claim", label: "Claim or reimbursement" },
  { value: "maturity", label: "Maturity or survival money" },
  { value: "premium_refund", label: "Premium given back" },
];

const WHAT_TEXT: Record<InsuranceRow["what"], string> = {
  premium: "Premium",
  claim: "Reimbursement received",
  maturity: "Maturity money",
  premium_refund: "Premium given back",
};
export const whatText = (row: InsuranceRow) =>
  row.what === "maturity" && !row.sure ? "From a life insurer" : WHAT_TEXT[row.what];

/** The insurer and the policy, with the end of the policy number where it is known. */
export const policyName = (p: Policy, privacy: boolean) =>
  payeeText(p.insurer, privacy) + (p.paper && !privacy ? `, ${p.paper.name}` : "") + (p.last4 && !privacy ? ` ••${p.last4}` : "");
