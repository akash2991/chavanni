import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { components } from "../api/schema";
import { OverviewPage, type OverviewPageProps } from "./OverviewPage";

type OverviewResponse = components["schemas"]["OverviewResponse"];

function makeOverview(overrides: Partial<OverviewResponse> = {}): OverviewResponse {
  return {
    as_of: "2026-12-28",
    scope_label: "Family (All PANs)",
    net_worth: null,
    total_invested: null,
    total_gain: null,
    total_gain_pct: null,
    bonus_stripping_adjustment: "0.00",
    day_change: null,
    day_change_pct: null,
    day_change_holdings_count: 0,
    day_change_dates: [],
    twr_pct: null,
    twr_annualised: false,
    benchmark_twr_pct: null,
    benchmark_label: null,
    xirr_pct: null,
    xirr_annualised: false,
    xirr_multi_root_warning: false,
    lead_sentence: "",
    freshness_chips: [],
    allocation_rows: [],
    twr_series: [],
    recent_events: [],
    risk_notes: [],
    holdings_count: 0,
    asset_mix: [],
    market_cap_mix: [],
    market_cap_eligible_count: 0,
    market_cap_unpriced_count: 0,
    market_cap_rate_missing_count: 0,
    sector_mix: [],
    top_holdings: [],
    top_gainers: [],
    top_losers: [],
    monthly_cashflows: [],
    cost_unknown_count: 0,
    cost_unknown_value: null,
    fd_snapshot_value: null,
    unpriced_count: 0,
    rate_missing_count: 0,
    xirr_excluded_count: 0,
    pending_bonus_note: null,
    twr_excluded_count: 0,
    returns_left_out: [],
    twr_split_date_shares: [],
    net_worth_quality: null,
    day_change_quality: null,
    invested_quality: null,
    gain_quality: null,
    xirr_quality: null,
    twr_quality: null,
    price_dates: [],
    plugin_cards: [],
    ...overrides,
  } as unknown as OverviewResponse;
}

function renderOverview(overrides: Partial<OverviewPageProps> = {}) {
  const onNavigate = vi.fn();
  const onOpenManual = vi.fn();
  const onEnterSample = vi.fn();
  const utils = render(
    <OverviewPage
      data={makeOverview()}
      privacy={false}
      themeKey="parchment"
      selectedPeriod="ALL"
      onSelectPeriod={vi.fn()}
      onNavigate={onNavigate}
      onOpenManual={onOpenManual}
      onEnterSample={onEnterSample}
      onDismissNote={vi.fn()}
      onSyncAll={vi.fn()}
      syncing={false}
      {...overrides}
    />
  );
  return { ...utils, onNavigate, onOpenManual, onEnterSample };
}

describe("OverviewPage empty states", () => {
  beforeEach(() => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: async () => ({ update: null, checking: false }),
      })
    );
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("shows full new-user onboarding for an empty All view with no accounts", () => {
    renderOverview({ bucket: "all", hasAccounts: false });

    expect(
      screen.getByRole("heading", { level: 1, name: /Start with your statements/i })
    ).toBeTruthy();
    expect(screen.getByRole("button", { name: /Explore with sample data/i })).toBeTruthy();
  });

  it("shows full new-user onboarding when a PAN is selected on an empty ledger with no accounts", () => {
    renderOverview({
      bucket: "all",
      selectedPan: "pan-1",
      hasAccounts: false,
      data: makeOverview({ scope_label: "Aarav" }),
    });

    expect(
      screen.getByRole("heading", { level: 1, name: /Start with your statements/i })
    ).toBeTruthy();
  });

  it("shows stocks-specific empty state without CAMS steps or sample-data offer, even with no accounts", () => {
    const { onNavigate, onOpenManual } = renderOverview({
      bucket: "stocks",
      hasAccounts: false,
      data: makeOverview({ scope_label: "Family (All PANs) · Stocks" }),
    });

    expect(screen.getByRole("heading", { level: 1, name: /No stocks/i })).toBeTruthy();
    expect(screen.queryByText(/CAMS/i)).toBeNull();
    expect(screen.queryByRole("button", { name: /Explore with sample data/i })).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: /Import statements/i }));
    expect(onNavigate).toHaveBeenCalledWith("inbox", { inboxTab: "upload" });

    fireEvent.click(screen.getByRole("button", { name: /Add a holding manually/i }));
    expect(onOpenManual).toHaveBeenCalledTimes(1);
  });

  it("routes empty NPS view to Holdings instead of the manual event form", () => {
    const { onNavigate, onOpenManual } = renderOverview({
      bucket: "nps",
      hasAccounts: true,
      data: makeOverview({ scope_label: "Family (All PANs) · NPS" }),
    });

    expect(screen.getByRole("heading", { level: 1, name: /No NPS/i })).toBeTruthy();
    expect(screen.queryByText(/CAMS/i)).toBeNull();
    expect(screen.queryByRole("button", { name: /Explore with sample data/i })).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: /Open NPS in Holdings/i }));
    expect(onNavigate).toHaveBeenCalledWith("holdings");
    expect(onOpenManual).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: /Import CSV in Inbox/i }));
    expect(onNavigate).toHaveBeenCalledWith("inbox", { inboxTab: "upload" });
  });

  it.each([
    { bucket: "etfs", scopeLabel: "Family (All PANs) · ETFs", heading: /No ETFs/i },
    { bucket: "mutual_funds", scopeLabel: "Family (All PANs) · MFs", heading: /No mutual funds/i },
    { bucket: "fixed_gold", scopeLabel: "Family (All PANs) · Fixed/Gold", heading: /No fixed-income or gold/i },
  ])("shows section-specific empty state for $bucket without sample-data offer", ({ bucket, scopeLabel, heading }) => {
    const { onNavigate, onOpenManual } = renderOverview({
      bucket,
      hasAccounts: true,
      data: makeOverview({ scope_label: scopeLabel }),
    });

    expect(screen.getByRole("heading", { level: 1, name: heading })).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Explore with sample data/i })).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: /Import statements/i }));
    expect(onNavigate).toHaveBeenCalledWith("inbox", { inboxTab: "upload" });

    fireEvent.click(screen.getByRole("button", { name: /Add a holding manually/i }));
    expect(onOpenManual).toHaveBeenCalledTimes(1);
  });

  it("shows empty-view guidance for an empty selected PAN when the ledger already has accounts", () => {
    const { onNavigate } = renderOverview({
      bucket: "all",
      selectedPan: "pan-2",
      hasAccounts: true,
      data: makeOverview({ scope_label: "Meera" }),
    });

    expect(screen.getByRole("heading", { level: 1, name: /No holdings/i })).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Explore with sample data/i })).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: /Import statements/i }));
    expect(onNavigate).toHaveBeenCalledWith("inbox", { inboxTab: "upload" });
  });

  it("never offers sample-data onboarding when already in sample mode", () => {
    renderOverview({
      bucket: "all",
      sampleMode: true,
      hasAccounts: false,
    });

    expect(screen.getByRole("heading", { level: 1, name: /No holdings/i })).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Explore with sample data/i })).toBeNull();
  });

  it("keeps the normal dashboard when holdings_count is 0 but recent_events exist", () => {
    renderOverview({
      bucket: "stocks",
      hasAccounts: true,
      data: makeOverview({
        scope_label: "Family (All PANs) · Stocks",
        holdings_count: 0,
        recent_events: [
          {
            id: 1,
            trade_date: "2026-04-01",
            event_type: "SELL",
            instrument_id: 1,
            instrument_name: "Sold Co",
            account_id: 1,
            account_label: "Zerodha",
            quantity: "-10",
            price: "100",
            amount: "1000",
            fees: "0",
            currency: "INR",
          } as unknown as components["schemas"]["RecentEventDto"],
        ],
      }),
    });

    expect(screen.queryByRole("heading", { level: 1, name: /No stocks/i })).toBeNull();
    expect(screen.queryByRole("heading", { level: 1, name: /Start with your statements/i })).toBeNull();
    expect(screen.getByRole("button", { name: /Sync feeds/i })).toBeTruthy();
  });
});
