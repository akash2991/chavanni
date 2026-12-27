import type { components } from "../../../api/schema";
import { formatDayMonth } from "../../../lib/istDate";

export type BankOverview = components["schemas"]["BankOverviewResponse"];
export type BankAccount = BankOverview["accounts"][number];
export type BankCategory = BankOverview["categories"][number];

export const HIDDEN = "Hidden in privacy mode";
const HIDDEN_NAME = "Name hidden";

/** Someone paid, or what the bank wrote about them. */
export const payeeText = (name: string, privacy: boolean) => (privacy ? HIDDEN_NAME : name);

/** An account's last digits are hidden in privacy mode, also inside a sentence. */
export const digitsHidden = (text: string, privacy: boolean) =>
  privacy ? text.replace(/••\s*\w+/g, "••••") : text;

export const accountText = (a: Pick<BankAccount, "bank" | "last4" | "owner_label">, privacy: boolean) =>
  `${a.owner_label}, ${digitsHidden(`${a.bank} ••${a.last4}`, privacy)}`;

export const count = (n: number, one: string, many = `${one}s`) =>
  `${n.toLocaleString("en-IN")} ${n === 1 ? one : many}`;

export const dayRange = (start: string, end: string) =>
  start === end ? formatDayMonth(start) : `${formatDayMonth(start)} to ${formatDayMonth(end)}`;

/** The month a period stands for, such as 2025-04, or "" when it isn't one. */
export const monthOf = (period: string) => (period.startsWith("month:") ? period.slice(6) : "");
