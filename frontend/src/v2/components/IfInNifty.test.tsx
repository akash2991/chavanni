import { cleanup, render } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import { IfInNifty } from "./IfInNifty";

afterEach(cleanup);

const COMPARED = {
  benchmark_xirr_pct: "8.3", benchmark_annualised: true, simulated_value: "1000000.00",
  counted_value: "1500000.00", diff_amount: "500000.00", reason_code: null, reason: null,
};
const text = (compared: React.ComponentProps<typeof IfInNifty>["compared"], privacy = false) =>
  render(<IfInNifty compared={compared} privacy={privacy} />).container.textContent;

it("says how far ahead or behind the Nifty 50 the money is", () => {
  expect(text(COMPARED)).toMatch(/If invested in Nifty 50: 8\.3% p\.a\. · .*₹5\.00 L.*ahead/);
  expect(text({ ...COMPARED, diff_amount: "-500000.00" })).toMatch(/₹5\.00 L.*behind/);
  expect(text(COMPARED, true)).not.toContain("5.00");
});

it("says why there is no comparison, and nothing without money put in", () => {
  const none = { ...COMPARED, benchmark_xirr_pct: null, simulated_value: null, diff_amount: null };
  expect(text({ ...none, reason_code: "negative_units", reason: "Withdrawals exceeded it." }))
    .toBe("If invested in Nifty 50: —Withdrawals exceeded it.");
  expect(text({ ...none, reason_code: "no_cashflows" })).toBe("");
});
