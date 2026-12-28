import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { components } from "../../api/schema";
import type { RangedReport } from "../hooks/useRangedReport";
import { NO_DATA, YEAR } from "../testRange";
import { REALIZED_CARD_ID } from "./cards";
import { NetWorthCard, Returns } from "./Headline";

type Contributions = components["schemas"]["ContributionsResponse"];
type Realized = components["schemas"]["RealizedProfitResponse"];

const split = {
  sip: "15000.00", lump_sum: "5000.00", total: "20000.00", sip_by_pattern: "4000.00",
  sip_count: 3, sip_by_pattern_count: 1, lump_sum_count: 1, unknown_count: 0,
};
const MONEY: Contributions = {
  range: YEAR,
  total: { split, sip_pct: "75.0", lump_sum_pct: "25.0", us_purchases_without_deposits: ["Ravi"] },
  mutual_funds: { rows: [], total: split },
  us_deposits: null,
  us_deposits_errors: [],
};
const NO_MONEY: Contributions = {
  range: NO_DATA,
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
  range: YEAR,
  partial_fy: null,
  fys: ["2026-27"],
  current_fy: "2026-27",
  classes: [],
  total: { key: "total", label: "Total", row, members: [] },
  holdings: [],
  stt_inr: null,
};

const report = <T,>(data: T | null, failed: string | null = null): RangedReport<T> => ({
  data, failed, retry: vi.fn(), loading: false, period: "1Y", setPeriod: vi.fn(),
});
const EXACT = { state: "exact", label: "Exact", note: null, link_path: null, reasons: [] };
const DATA = {
  as_of: "2026-12-28",
  scope_label: "Family",
  net_worth: "250000.00",
  net_worth_quality: EXACT,
  day_change: "-1200.00",
  day_change_pct: "-0.5",
  day_change_quality: EXACT,
  day_change_holdings_count: 3,
  day_change_dates: ["2026-12-24"],
  holdings_count: 4,
  total_gain: "50000.00",
  total_gain_pct: "25.0",
  total_invested: "200000.00",
  gain_quality: EXACT,
  xirr_pct: "11.2",
  xirr_annualised: true,
  xirr_excluded_count: 0,
  xirr_quality: EXACT,
  us_wallet_value: "9000.00",
} as unknown as components["schemas"]["OverviewResponse"];

const onDetails = vi.fn();
const headline = (
  contributions: RangedReport<Contributions>,
  realized: RangedReport<Realized>,
  privacy = false,
  data: object = {}
) => (
  <>
    <NetWorthCard
      panId=""
      data={{ ...DATA, ...data }}
      privacy={privacy}
    />
    <Returns
      data={{ ...DATA, ...data }}
      contributions={contributions}
      realized={realized}
      privacy={privacy}
      onDetails={onDetails}
    />
  </>
);
const tile = (name: string) => screen.getByRole("group", { name }).textContent;

afterEach(cleanup);

describe("Net worth and returns", () => {
  it("tells gain on what is held apart from profit on what was sold", () => {
    render(headline(report(MONEY), report(SOLD)));
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("₹2,50,000");
    expect(tile("Gain on what you hold")).toContain("▲ +₹50,000 (+25.0%)");
    expect(tile("Gain on what you hold")).toContain("₹2,00,000 paid");
    expect(tile("Profit on what you sold")).toContain("▲ +₹12,500");
    expect(tile("Profit on what you sold")).toContain("28 Dec 2025 to 28 Dec 2026");
    expect(screen.getByRole("group", { name: "Date range: Profit on what you sold" })).toBeTruthy();
    expect(tile("Profit on what you sold")).toContain("2 sales are left out");
    expect(tile("Return on your money (XIRR)")).toContain("+11.2% p.a.");
    expect(tile("Money put in")).toContain("₹20,000");
    expect(tile("Money put in")).toContain("SIP₹15,000 75.0%Lump sum₹5,000 25.0%");
    expect(tile("Money put in")).toContain("US purchases aren't included for Ravi");
  });

  it("asks for the card behind a figure", () => {
    render(headline(report(MONEY), report(SOLD)));
    fireEvent.click(screen.getByRole("button", { name: "Profit on what you sold: details" }));
    expect(onDetails).toHaveBeenCalledWith(REALIZED_CARD_ID);
  });

  it("hides every amount in privacy mode", () => {
    const note = { pending_bonus_note: "Includes a bonus worth ₹1,234." };
    const { container } = render(headline(report(MONEY), report(SOLD), true, note));
    expect(container.textContent).not.toMatch(/[₹$]\s?\d/);
    expect(container.textContent).toContain("+25.0%");
  });

  it("shows — and never zero for what isn't known, and says so with a badge", () => {
    const quality = { ...EXACT, state: "unknown", label: "No cost", note: "Costs are missing.", reasons: [{ code: "x", label: "No cost", note: "n", count: 1, value: null, value_unknown: true, link_path: null }] };
    const { container } = render(
      headline(
        report({ ...NO_MONEY, us_deposits_errors: ["Deposit 3: date is in the future."] }),
        report({ ...SOLD, range: NO_DATA, total: null }),
        false,
        {
          net_worth: null, day_change: null, day_change_pct: null, total_gain: null,
          total_gain_pct: null, total_invested: null, xirr_pct: null, us_wallet_value: null,
          gain_quality: quality,
        }
      )
    );
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("—");
    expect(tile("Gain on what you hold")).toContain("—");
    expect(tile("Gain on what you hold")).toContain("No cost");
    expect(tile("Profit on what you sold")).toContain("Nothing sold yet");
    expect(tile("Money put in")).toContain("—The total isn't known");
    expect(container.textContent).not.toMatch(/₹0/);
  });

  it("shows loading, and lets a failed figure be tried again", () => {
    const failed = report<Contributions>(null, "offline");
    render(headline(failed, report<Realized>(null)));
    expect(screen.getByRole("status").textContent).toBe("Loading…");
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(failed.retry).toHaveBeenCalled();
  });
});
