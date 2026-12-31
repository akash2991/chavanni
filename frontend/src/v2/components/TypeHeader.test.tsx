import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { components } from "../../api/schema";
import type { RangedReport } from "../hooks/useRangedReport";
import type { Holding } from "./holdingFigures";
import { TypeHeader } from "./TypeHeader";

type Overview = components["schemas"]["OverviewResponse"];

const EXACT = { state: "exact", label: "Exact", note: null, link_path: null, reasons: [] };
const holding = (id: number, value: string, cost: string, gain: string) =>
  ({
    instrument_id: id, name: `Sample ${id}`, kind: "mutual_fund", currency: "INR",
    market_value: value, cost_basis: cost, unrealized_gain: gain, quality: EXACT,
  }) as unknown as Holding;
const HELD = [holding(1, "6000.00", "5000.00", "1000.00"), holding(2, "4000.00", "4500.00", "-500.00")];
const DATA = {
  as_of: "2026-12-28", day_change: "120.00", day_change_pct: "1.2", day_change_quality: EXACT,
  day_change_holdings_count: 1, day_change_dates: ["2026-12-28"], holdings_count: 2, gain_cost: "9500.00",
  xirr_pct: "11.2", xirr_annualised: true, xirr_excluded_count: 1, xirr_quality: EXACT,
  benchmark_equivalent: {
    benchmark_xirr_pct: null, benchmark_annualised: true, diff_amount: null, reason_code: "prices_missing",
    reason: "Index prices are missing.",
  },
} as unknown as Overview;
const report = (over: Partial<RangedReport<Overview>> = {}): RangedReport<Overview> => ({
  data: DATA, failed: null, retry: vi.fn(), loading: false, period: "1Y", setPeriod: vi.fn(), ...over,
});
const header = (overview: RangedReport<Overview>, privacy = false, holdings = HELD, bucket = "funds") => {
  render(<TypeHeader bucket={bucket} holdings={holdings} summary={null} overview={overview} privacy={privacy} onSelectBucket={vi.fn()} />);
  return screen.getByRole("group", { name: "Totals" });
};

afterEach(cleanup);

describe("TypeHeader", () => {
  it("says where the gold and silver ones are, with their value, and goes there", () => {
    const under = { inr: { value: "202672.00" } };
    const summary = { totals: null, under_metals: under } as unknown as components["schemas"]["HoldingsSummaryResponse"];
    const go = vi.fn();
    const at = (bucket: string, given: typeof summary | null) => (
      <TypeHeader bucket={bucket} holdings={HELD} summary={given} overview={report()} privacy={false} onSelectBucket={go} />
    );
    const { container, rerender } = render(at("india_stocks", summary));
    expect(container.textContent).toContain("Gold and silver ETFs, ₹2,02,672, are under Metals");
    fireEvent.click(screen.getByRole("button", { name: "Metals" }));
    expect(go).toHaveBeenCalledWith("metals");
    rerender(at("funds", summary));
    expect(container.textContent).toContain("Gold and silver funds, ₹2,02,672");
    rerender(at("funds", { ...summary, under_metals: null }));
    expect(container.textContent).not.toContain("Gold and silver");
  });

  it("has the type's name, value, cost, gain and XIRR, and one mark for what they mean", () => {
    const text = header(report()).textContent!;
    expect(screen.getByRole("heading", { level: 1, name: "Mutual funds" })).toBeTruthy();
    for (const part of ["Value₹10,000", "today", "Invested₹9,500", "+₹500", "+5.3%", "+11.2% p.a."]) expect(text).toContain(part);
    // Why the index figure isn't known is behind the mark, so the header keeps its height.
    expect(text).toContain("If invested in Nifty 50: —");
    expect(text).not.toContain("Index prices are missing.");
    fireEvent.click(screen.getByRole("button", { name: /^Explain Mutual funds/ }));
    expect(document.body.textContent).toContain("Index prices are missing.");
    expect(document.body.textContent).toContain("It covers 1 of 2 holdings");
    expect(document.body.textContent).toContain("It leaves out 1 holding.");
  });

  it("says that the change in a day isn't known only for a type that has prices", () => {
    const unknown = report({ data: { ...DATA, day_change: null } });
    expect(header(unknown).textContent).toContain("Change in a day isn't known");
    cleanup();
    expect(header(unknown, false, HELD, "ppf").textContent).not.toContain("Change in a day");
  });

  it("compares with the Nifty 50 only the types held for growth", () => {
    for (const bucket of ["fixed", "epf", "ppf", "property"]) {
      expect(header(report(), false, HELD, bucket).textContent).not.toContain("Nifty");
      fireEvent.click(screen.getByRole("button", { name: /^Explain/ }));
      expect(document.body.textContent).toContain("The yearly return on your money");
      expect(document.body.textContent).not.toContain("Nifty");
      cleanup();
    }
    expect(header(report(), false, HELD, "metals").textContent).toContain("If invested in Nifty 50");
  });

  it("shows what the holdings say before the rest has come, and never a zero for it", () => {
    const text = header(report({ data: null, loading: true })).textContent!;
    expect(text).toContain("Value₹10,000");
    expect(screen.getAllByText("Loading")).toHaveLength(2);
    expect(text).not.toMatch(/₹0/);
  });

  it("says when the rest couldn't be loaded, and tries again", () => {
    const retry = vi.fn();
    expect(header(report({ data: null, failed: "No answer.", retry })).textContent).toContain("XIRR—");
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(retry).toHaveBeenCalled();
  });

  it("hides every amount in privacy mode, and claims no day's change of nothing", () => {
    expect(header(report(), true).textContent).not.toMatch(/[₹$]\s?\d/);
    cleanup();
    expect(header(report({ data: { ...DATA, day_change: null } }), false, []).textContent).not.toContain("Change in a day");
  });
});
