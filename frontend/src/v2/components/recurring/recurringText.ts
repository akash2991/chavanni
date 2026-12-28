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
  { value: "house_help", label: "House help" },
  { value: "subscriptions", label: "Subscriptions" },
  { value: "help", label: "Regular people" },
  { value: "other", label: "Other" },
];
export const groupLabel = (group: string) => GROUPS.find((g) => g.value === group)?.label ?? group;

export const EVERY: { value: Every; label: string; per: string }[] = [
  { value: "monthly", label: "Every month", per: "a month" },
  { value: "two_monthly", label: "Every 2 months", per: "every 2 months" },
  { value: "quarterly", label: "Every 3 months", per: "every 3 months" },
  { value: "half_yearly", label: "Every 6 months", per: "every 6 months" },
  { value: "yearly", label: "Every year", per: "a year" },
  { value: "irregular", label: "At odd times", per: "in the last year" },
];
export const per = (every: Every) => EVERY.find((e) => e.value === every)!.per;

/** Every cost on the page is for a year, or that divided by 12. */
export type Unit = "year" | "month";
export const UNIT_TEXT: Record<Unit, string> = { year: "a year", month: "a month" };
export const costIn = (cost: { yearly: string; monthly: string }, unit: Unit) => (unit === "year" ? cost.yearly : cost.monthly);

const KEY = "chavanni_recurring_unit";
export function savedUnit(): Unit {
  try {
    return localStorage.getItem(KEY) === "month" ? "month" : "year";
  } catch {
    return "year";
  }
}
export function saveUnit(unit: Unit): void {
  try {
    localStorage.setItem(KEY, unit);
  } catch {
    // Storage is full or blocked: the choice lasts until the page closes.
  }
}

/** What it is called on its card. A policy's kind tells two with one insurer apart. */
export function itemName(item: RecurringItem, privacy: boolean): string {
  const name = payeeText(item.name, privacy);
  return item.kind && item.kind !== item.name ? `${name} · ${item.kind}` : name;
}
