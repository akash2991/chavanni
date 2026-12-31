import { expect, it } from "vitest";
import { yearBar } from "./yearlyWorth";

const year = (net_worth: string | null, added: string | null, first_counted = "0.00") => ({
  fy: "2025-26", as_of: "2026-03-31", net_worth, added, first_counted,
});

it("puts what a year added on top of what was there", () => {
  expect(yearBar(year("150.00", "50.00"), 100)).toEqual({ before: 100, firstCounted: 0, added: 50, lost: 0 });
});

it("keeps a bank balance first counted that year apart from what was added", () => {
  expect(yearBar(year("180.00", "50.00", "30.00"), 100)).toEqual({ before: 100, firstCounted: 30, added: 50, lost: 0 });
});

it("shows a loss above what is left", () => {
  expect(yearBar(year("70.00", "-30.00"), 100)).toEqual({ before: 70, firstCounted: 0, added: 0, lost: 30 });
  expect(yearBar(year("110.00", "-20.00", "30.00"), 100)).toEqual({ before: 100, firstCounted: 10, added: 0, lost: 20 });
});

it("draws one whole bar when there is nothing to compare with, and none when the value isn't known", () => {
  expect(yearBar(year("70.00", null), null)).toEqual({ before: 70, firstCounted: 0, added: 0, lost: 0 });
  expect(yearBar(year("-20.00", "-120.00"), 100)).toEqual({ before: -20, firstCounted: 0, added: 0, lost: 0 });
  expect(yearBar(year(null, null), 100).before).toBeNull();
});
