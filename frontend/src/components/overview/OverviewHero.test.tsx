import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { components } from "../../api/schema";
import { OverviewHero } from "./OverviewHero";

type OverviewResponse = components["schemas"]["OverviewResponse"];

const hero = (privacy: boolean, counts: Partial<OverviewResponse> = {}, onNavigate = vi.fn()) =>
  render(
    <OverviewHero
      data={
        {
          net_worth: "512000",
          total_invested: "10000",
          total_gain: "2000",
          fd_snapshot_value: "500000",
          twr_pct: "12.0",
          benchmark_twr_pct: "10.0",
          benchmark_label: "Nifty 50 (no dividends)",
          holdings_count: 2,
          cost_unknown_count: 0,
          unpriced_count: 0,
          xirr_excluded_count: 1,
          ...counts,
        } as unknown as OverviewResponse
      }
      privacy={privacy}
      syncing={false}
      onNavigate={onNavigate}
      onSyncAll={vi.fn()}
    />
  );

describe("OverviewHero", () => {
  it("says how much Invested leaves out and which Nifty figure is compared", () => {
    const { container, unmount } = hero(false);
    expect(screen.getByText("Leaves out ₹5.00 L of FD balances")).toBeTruthy();
    expect(container.textContent).toContain("Nifty 50 (no dividends): +10.0%");
    unmount();
    // Privacy mode hides that amount too.
    expect(hero(true).container.textContent).not.toContain("5.00");
  });

  it("counts holdings without a price apart from those without an exchange rate", () => {
    const text = hero(false, { unpriced_count: 3, rate_missing_count: 1 }).container.textContent;
    expect(text).toContain("2 without a price.");
    expect(text).toContain("1 without an exchange rate.");
  });

  it("names the shares TWR leaves out for a split date and opens each one", () => {
    const onNavigate = vi.fn();
    const { container } = hero(
      false,
      {
        twr_split_date_shares: [
          { instrument_id: 7, name: "AMD Inc" },
          { instrument_id: 3, name: "NVIDIA Corp" },
        ],
      },
      onNavigate
    );
    expect(container.textContent).toContain(
      "Split date needs checking, so TWR leaves out AMD Inc, NVIDIA Corp."
    );
    fireEvent.click(screen.getByRole("button", { name: "NVIDIA Corp" }));
    expect(onNavigate).toHaveBeenCalledWith("holdings", { instrumentId: 3 });
  });

  it("keeps Net worth and 1D exact while compacting KPI strip figures with hover titles", () => {
    const { container } = render(
      <OverviewHero
        data={
          {
            net_worth: "45490260",
            day_change: "157326",
            day_change_pct: "0.3",
            total_invested: "35029667",
            total_gain: "8976993",
            total_gain_pct: "25.6",
            twr_pct: "12.0",
            benchmark_twr_pct: "10.0",
            holdings_count: 10,
            cost_unknown_count: 0,
            unpriced_count: 0,
            xirr_excluded_count: 0,
          } as unknown as OverviewResponse
        }
        privacy={false}
        syncing={false}
        onNavigate={vi.fn()}
        onSyncAll={vi.fn()}
      />
    );

    const netWorth = screen.getByText("₹4,54,90,260");
    expect(netWorth.getAttribute("title")).toBeNull();
    const dayChange = screen.getByText("▲ +₹1,57,326 (+0.3%)");
    expect(dayChange.getAttribute("title")).toBeNull();
    const invested = screen.getByText("₹3.50 Cr");
    expect(invested.getAttribute("title")).toBe("₹3,50,29,667");
    const gainAmount = screen.getByText("▲ +₹89.77 L");
    expect(screen.getByText("(+25.6%)")).toBeTruthy();
    expect(gainAmount.parentElement?.getAttribute("title")).toBe("+₹89,76,993");
    expect(container.querySelectorAll('[title*="₹"]').length).toBe(2);
  });

  it("shows the If invested in Nifty 50 line, masks it in privacy mode, and shows unknown reasons", () => {
    const { container, unmount } = hero(false, {
      benchmark_equivalent: {
        benchmark_xirr_pct: "8.3",
        benchmark_annualised: true,
        simulated_value: "1825000.00",
        counted_value: "2500000.00",
        diff_amount: "675000.00",
        reason_code: null,
        reason: null,
      },
    });
    expect(container.textContent).toContain("If invested in Nifty 50: 8.3% p.a. · ₹6.75 L ahead");
    unmount();

    const priv = hero(true, {
      benchmark_equivalent: {
        benchmark_xirr_pct: "8.3",
        benchmark_annualised: true,
        simulated_value: "1825000.00",
        counted_value: "2500000.00",
        diff_amount: "675000.00",
        reason_code: null,
        reason: null,
      },
    });
    expect(priv.container.textContent).not.toContain("6.75");
    priv.unmount();

    const behind = hero(false, {
      benchmark_equivalent: {
        benchmark_xirr_pct: "14.2",
        benchmark_annualised: true,
        simulated_value: "1125000.00",
        counted_value: "1000000.00",
        diff_amount: "-125000.00",
        reason_code: null,
        reason: null,
      },
    });
    expect(behind.container.textContent).toContain("If invested in Nifty 50: 14.2% p.a. · ₹1.25 L behind");
    behind.unmount();

    const unknown = hero(false, {
      benchmark_equivalent: {
        benchmark_xirr_pct: null,
        benchmark_annualised: true,
        simulated_value: null,
        counted_value: "500000.00",
        diff_amount: null,
        reason_code: "negative_units",
        reason: "Withdrawals exceeded the simulated Nifty 50 balance.",
      },
    });
    expect(unknown.container.textContent).toContain("If invested in Nifty 50: —");
    expect(unknown.container.textContent).toContain("Withdrawals exceeded the simulated Nifty 50 balance.");
  });

  it("explains If invested in Nifty 50 in the XIRR help tip when shown", () => {
    const { unmount } = hero(false, {
      benchmark_equivalent: {
        benchmark_xirr_pct: "8.3",
        benchmark_annualised: true,
        simulated_value: "1825000.00",
        counted_value: "2500000.00",
        diff_amount: "675000.00",
        reason_code: null,
        reason: null,
      },
    });
    fireEvent.click(screen.getByRole("button", { name: "Explain XIRR (Extended Internal Rate of Return)" }));
    expect(screen.getByRole("tooltip").textContent).toContain(
      "If invested in Nifty 50 puts those same cashflows into Nifty 50 TRI (dividends reinvested) over all history"
    );
    unmount();

    hero(false, { benchmark_equivalent: null });
    fireEvent.click(screen.getByRole("button", { name: "Explain XIRR (Extended Internal Rate of Return)" }));
    expect(screen.getByRole("tooltip").textContent).not.toContain("If invested in Nifty 50");
  });
});
