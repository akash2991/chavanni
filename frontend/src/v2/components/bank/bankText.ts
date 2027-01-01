import type { components } from "../../../api/schema";
import { formatDayMonth } from "../../../lib/istDate";

export type BankOverview = components["schemas"]["BankOverviewResponse"];
export type BankAccount = BankOverview["accounts"][number];

export const HIDDEN = "Hidden in privacy mode";
const HIDDEN_NAME = "Name hidden";

/** Someone paid, or what the bank wrote about them. */
export const payeeText = (name: string, privacy: boolean) => (privacy ? HIDDEN_NAME : name);

/** An account's last digits are hidden in privacy mode, also inside a sentence. */
export const digitsHidden = (text: string, privacy: boolean) =>
  privacy ? text.replace(/••\s*\w+/g, "••••") : text;

/** A payment's category. Rent for tax is said too: Bank counts it as a family transfer. */
export const categoryText = (
  data: BankOverview,
  t: Pick<components["schemas"]["BankTransactionDto"], "category" | "family_rent" | "parts">
) =>
  t.parts.length > 0
    ? `Split: ${t.parts.map((p) => p.label).join(" + ")}`
    : (data.categories.find((c) => c.key === t.category)?.label ?? t.category) +
      (t.family_rent?.is_rent ? " · rent for tax" : "");

export const accountName = (a: Pick<BankAccount, "bank" | "last4">, privacy: boolean) =>
  digitsHidden(`${a.bank} ••${a.last4}`, privacy);

export const accountText = (a: Pick<BankAccount, "bank" | "last4" | "owner_label">, privacy: boolean) =>
  `${a.owner_label}, ${accountName(a, privacy)}`;

export const count = (n: number, one: string, many = `${one}s`) =>
  `${n.toLocaleString("en-IN")} ${n === 1 ? one : many}`;

export const dayRange = (start: string, end: string) =>
  start === end ? formatDayMonth(start) : `${formatDayMonth(start)} to ${formatDayMonth(end)}`;

/** The month a period stands for, such as 2025-04, or "" when it isn't one. */
export const monthOf = (period: string) => (period.startsWith("month:") ? period.slice(6) : "");

/** A month such as 2025-04, as Apr: for the foot of a narrow bar. */
export const shortMonth = (month: string) =>
  new Date(`${month}-01T00:00:00Z`).toLocaleDateString("en-GB", { month: "short", timeZone: "UTC" }).slice(0, 3);
