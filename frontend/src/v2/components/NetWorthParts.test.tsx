import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { components } from "../../api/schema";
import { OWN_CURRENCIES } from "../lib/currency";
import { buildHeroChartOption } from "../adapted/lib/overviewCharts";
import type { ChartTokens } from "../../charts/theme";
import { MARK_NAME, withBankMarks } from "./bankMarks";
import { BankOnChart, NetWorthParts } from "./NetWorthParts";

type Overview = components["schemas"]["OverviewResponse"];

const point = (as_of: string, portfolio_value: string) => ({
  as_of, portfolio_value, invested: "1.00", twr_pct: null, benchmark_pct: null, bank_value: null,
});
const DATA = {
  us_wallet_value: "9000.00",
  twr_series: [point("2026-03-01", "100.00"), point("2026-04-02", "900.00"), point("2026-05-01", "950.00")],
  bank: {
    value: "30000.00", old_value: "20000.00",
    accounts: [
      { owner: "Asha", account: "SBI ••1111", balance: "10000.00", as_of: "2026-12-27", old: false },
      { owner: "Ravi HUF", account: "Axis Bank ••2222", balance: "20000.00", as_of: "2026-03-31", old: true },
      { owner: "Ravi", account: "SBI ••3333", balance: null, as_of: null, old: false },
    ],
    starts: [{ day: "2026-04-01", accounts: ["Axis Bank ••2222"] }],
    gaps: [{ start: "2026-06-01", end: "2026-06-30", account: "SBI ••1111" }],
  },
} as unknown as Overview;

afterEach(() => vi.unstubAllGlobals());

describe("what net worth is made of", () => {
  it("says how much is bank money, how much of it is old, and which balance is in doubt", async () => {
    const notes = {
      us_account: null,
      unsure_balances: [
        {
          owner: "Ravi HUF", accounts: ["Axis Bank ••2222"], as_of: "2026-03-31", balance: "20000.00",
          left: "50000.00", reached: null, too_high_by_at_most: "20000.00",
          transfers: [{ day: "2026-07-18", other_owner: "Asha", other_account: "SBI ••1111", amount: "50000.00", left: true }],
        },
      ],
    };
    const asked = vi.fn(async (_url: string) => new Response(JSON.stringify(notes), {
      headers: { "Content-Type": "application/json" },
    }));
    vi.stubGlobal("fetch", asked);
    const { container } = render(<NetWorthParts data={DATA} panId="" privacy={false} />);
    expect(container.textContent).toBe("Show the parts");
    expect(asked).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Show the parts" }));
    await screen.findByText(/real balance isn't known/);
    expect(container.textContent).toContain("Since then ₹50,000 left it for family accounts, so");
    // Never more than the old balance, however much was sent since.
    expect(container.textContent).toContain("too high by at most ₹20,000, unless the account was overdrawn");
    expect(container.textContent).toContain("₹50,000 from Ravi HUF to Asha");
    // A balance nobody knows isn't zero.
    expect(container.textContent).toContain("SBI ••3333: —, no statement yet");
  });

  it("shows nothing without bank money or dollar cash", () => {
    const { container } = render(
      <NetWorthParts data={{ ...DATA, bank: null, us_wallet_value: null }} panId="" privacy={false} />
    );
    expect(container.innerHTML).toBe("");
  });

  it("marks the first point after an account joins, and names it", () => {
    const build = buildHeroChartOption(DATA.twr_series, "wealth", false);
    const { series } = withBankMarks(build, DATA, OWN_CURRENCIES)({} as ChartTokens);
    expect(series.at(-1)).toMatchObject({ name: MARK_NAME, data: [["2026-04-02", 900]] });
    expect(withBankMarks(build, { ...DATA, bank: null }, OWN_CURRENCIES)).toBe(build);
    const { rerender } = render(<BankOnChart bank={DATA.bank} privacy={false} />);
    fireEvent.click(screen.getByRole("button", { name: "Explain bank money in this chart" }));
    expect(document.body.textContent).toContain("Axis Bank ••2222");
    expect(document.body.textContent).toContain("Without a statement the last balance stays: SBI ••1111");
    rerender(<BankOnChart bank={DATA.bank} privacy />);
    expect(document.body.textContent).toContain("Without a statement the last balance stays");
    expect(document.body.textContent).not.toMatch(/1111|2222/);
  });
});
