import type { components } from "../../api/schema";

type Year = components["schemas"]["YearWorthDto"];

/** The pieces of one year's bar, bottom to top. They end at net worth, or above it by what the year lost. */
export interface YearBar {
  before: number | null;
  firstCounted: number;
  added: number;
  lost: number;
}

/** `previous` is the net worth of the year before. Below zero there is nothing to stack, so the bar is whole. */
export function yearBar(year: Year, previous: number | null): YearBar {
  const whole = { before: year.net_worth === null ? null : Number(year.net_worth), firstCounted: 0, added: 0, lost: 0 };
  if (whole.before === null || year.added === null || previous === null) return whole;
  const added = Number(year.added);
  const there = previous + Number(year.first_counted);
  const before = Math.min(previous, there, whole.before);
  if (before < 0) return whole;
  return {
    before,
    firstCounted: Math.min(there, whole.before) - before,
    added: Math.max(added, 0),
    lost: Math.max(-added, 0),
  };
}
