import type { components } from "../api/schema";

/** A made-up year for tests, with data from before it. */
export const YEAR: components["schemas"]["RangeDto"] = {
  period: "1Y", start: "2025-12-28", end: "2026-12-28", data_from: "2024-04-10",
};
export const NO_DATA = { ...YEAR, data_from: null };
export const ALL_TIME = { ...YEAR, period: "ALL", start: null };
