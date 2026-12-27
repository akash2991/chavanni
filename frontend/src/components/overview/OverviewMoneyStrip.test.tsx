import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { components } from "../../api/schema";
import type { ScopedReport } from "../../hooks/useScopedReport";
import { OverviewMoneyStrip, REALIZED_CARD_ID } from "./OverviewMoneyStrip";

type Contributions = components["schemas"]["ContributionsResponse"];
type Realized = components["schemas"]["RealizedProfitResponse"];

const split = {
  sip: "15000.00", lump_sum: "5000.00", total: "20000.00", sip_by_pattern: "4000.00",
  sip_count: 3, sip_by_pattern_count: 1, lump_sum_count: 1, unknown_count: 0,
};
const MONEY: Contributions = {
  total: { split, sip_pct: "75.0", lump_sum_pct: "25.0", us_purchases_without_deposits: ["Ravi"] },
  mutual_funds: { rows: [], total: split },
  us_deposits: null,
  us_deposits_errors: [],
};
const NO_MONEY: Contributions = {
  total: { split: null, sip_pct: null, lump_sum_pct: null, us_purchases_without_deposits: [] },
  mutual_funds: null,
  us_deposits: null,
  us_deposits_errors: [],
};
const period = (gain: string, unknown_count = 0) => ({
  inr: { gain, sale_value: "100.00", cost: "50.00", sale_count: 1, unknown_count },
  native: null,
});
const row = {
  native_currency: null,
  lifetime: period("12500.00", 2),
  by_fy: { "2026-27": period("-300.00") } as Record<string, ReturnType<typeof period>>,
};
const SOLD: Realized = {
  fys: ["2026-27"],
  current_fy: "2026-27",
  classes: [],
  total: { key: "total", label: "Total", row, members: [] },
  holdings: [],
  stt_inr: null,
};

const report = <T,>(data: T | null, failed: string | null = null): ScopedReport<T> => ({
  data, failed, retry: vi.fn(),
});
const strip = (
  contributions: ScopedReport<Contributions>, realized: ScopedReport<Realized>, privacy = false
) => <OverviewMoneyStrip contributions={contributions} realized={realized} privacy={privacy} />;
const tile = (name: string) => screen.getByRole("group", { name });

afterEach(cleanup);

describe("OverviewMoneyStrip", () => {
  it("shows the totals, the split and what is left out", () => {
    render(strip(report(MONEY), report(SOLD)));
    const sold = tile("Realized profit").textContent;
    expect(sold).toContain("▲ +₹12,500");
    expect(sold).toContain("This year (FY 2026-27)▼ −₹300");
    expect(sold).toContain("2 sales are left out");
    const money = tile("Money put in").textContent;
    expect(money).toContain("₹20,000");
    expect(money).toContain("SIP₹15,000 75.0%");
    expect(money).toContain("Lump sum₹5,000 25.0%");
    expect(money).toContain("including money since withdrawn or units sold");
    expect(money).toContain("₹4,000 of the SIP figure is an estimate");
    expect(money).toContain("US purchases aren't included for Ravi");
  });

  it("goes to the detailed card", () => {
    render(
      <>
        {strip(report(MONEY), report(SOLD))}
        <section id={REALIZED_CARD_ID} tabIndex={-1} />
      </>
    );
    fireEvent.click(screen.getByRole("button", { name: "Realized profit: details" }));
    expect(document.activeElement?.id).toBe(REALIZED_CARD_ID);
  });

  it("hides every amount in privacy mode", () => {
    const { container } = render(strip(report(MONEY), report(SOLD), true));
    expect(container.textContent).not.toMatch(/[₹$]\s?\d/);
  });

  it("never shows zero for nothing, loading or an unknown sum", () => {
    const { container, rerender } = render(strip(report<Contributions>(null), report<Realized>(null)));
    expect(screen.getAllByRole("status")).toHaveLength(2);
    rerender(strip(report(NO_MONEY), report({ ...SOLD, total: null })));
    expect(tile("Realized profit").textContent).toContain("Nothing sold");
    expect(tile("Money put in").textContent).toContain("No mutual fund purchases or US bank deposits");
    expect(screen.queryByRole("button")).toBeNull();
    rerender(
      strip(
        report({ ...NO_MONEY, us_deposits_errors: ["Deposit 3: date is in the future."] }),
        report({ ...SOLD, current_fy: "2027-28" })
      )
    );
    expect(tile("Money put in").textContent).toContain("—The total isn't known");
    expect(tile("Realized profit").textContent).toContain("no sales");
    expect(container.textContent).not.toContain("₹0");
  });

  it("points a failed tile to Try again", () => {
    render(strip(report<Contributions>(null, "offline"), report(SOLD)));
    expect(tile("Money put in").textContent).toContain("Couldn't be loaded");
    expect(screen.getByRole("button", { name: "Money put in: details" })).toBeTruthy();
  });
});
