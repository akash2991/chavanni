import type { components } from "../api/schema";

const END = 2026;
/** A made-up year for tests, with data from before it. */
export const YEAR: components["schemas"]["RangeDto"] = {
  period: "1Y", start: `${END - 1}-12-28`, end: `${END}-12-28`, data_from: `${END - 2}-04-10`,
};
export const NO_DATA = { ...YEAR, data_from: null };
export const ALL_TIME = { ...YEAR, period: "ALL", start: null };
