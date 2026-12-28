import type { components } from "../../../api/schema";
import { payeeText } from "../bank/bankText";

export type Recurring = components["schemas"]["RecurringResponse"];
export type RecurringItem = components["schemas"]["RecurringItemDto"];
export type Group = RecurringItem["group"];
export type Every = RecurringItem["every"];

/** In the order the server lists them, which is also the order of their colours. */
export const GROUPS: { value: Group; label: string }[] = [
  { value: "rent", label: "Rent" },
  { value: "loan", label: "Loan EMI" },
  { value: "insurance", label: "Insurance" },
  { value: "bills", label: "Bills & utilities" },
  { value: "subscriptions", label: "Subscriptions" },
  { value: "help", label: "Help & regular people" },
  { value: "other", label: "Other" },
];
export const groupLabel = (group: string) => GROUPS.find((g) => g.value === group)?.label ?? group;

export const EVERY: { value: Every; label: string; per: string }[] = [
  { value: "monthly", label: "Every month", per: "a month" },
  { value: "quarterly", label: "Every 3 months", per: "every 3 months" },
  { value: "half_yearly", label: "Every 6 months", per: "every 6 months" },
  { value: "yearly", label: "Every year", per: "a year" },
];
export const per = (every: Every) => EVERY.find((e) => e.value === every)!.per;

/** What it is called on its card. A policy's kind tells two with one insurer apart. */
export function itemName(item: RecurringItem, privacy: boolean): string {
  const name = payeeText(item.name, privacy);
  return item.kind && item.kind !== item.name ? `${name} · ${item.kind}` : name;
}
