import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { components } from "../../api/schema";
import { QualityUiContext } from "../../components/common/QualityBadge";
import { CurrencyContext, type CurrencyView } from "../../lib/currency";
import { OriginalSummaryNotes } from "../components/OriginalSummaryNotes";
import { screenSwitchItems } from "../screens";
import { versioned } from "../versioned";
import { SummaryV2, type SummaryV2Props } from "./SummaryV2";

vi.mock("../../charts/LedgerChart", () => ({
  LedgerChart: ({ title, tableRows }: { title: string; tableRows: string[][] }) => (
    <section aria-label={title}>{tableRows.map((row) => row.join(" ")).join(" | ")}</section>
  ),
}));
vi.mock("../../components/overview/UpdateNotice", () => ({ UpdateNotice: () => null }));

type Overview = components["schemas"]["OverviewResponse"];

const EXACT = { state: "exact", label: "Exact", note: null, link_path: null, reasons: [] };
const DATA = {
  as_of: "2026-12-28", scope_label: "Family", holdings_count: 3,
  net_worth: "400000.00", net_worth_quality: EXACT,
  day_change: null, day_change_pct: null, day_change_quality: EXACT, day_change_holdings_count: 0,
  total_gain: "50000.00", total_gain_pct: "25.0", total_invested: "200000.00", gain_quality: EXACT,
  xirr_pct: "11.2", xirr_annualised: true, xirr_excluded_count: 0, xirr_quality: EXACT,
  cost_unknown_count: 0, unpriced_count: 0, rate_missing_count: 0,
  twr_pct: null, benchmark_twr_pct: null, twr_series: [], monthly_cashflows: [],
  allocation_rows: [
    { label: "Made-up Metals", market_value: "300000.00", pct: "75.0", unrealized_gain: null, quality: EXACT },
    { label: "Cash", market_value: "100000.00", pct: "25.0", unrealized_gain: null, quality: EXACT },
  ],
  freshness_chips: [], risk_notes: [], recent_events: [], top_holdings: [], top_gainers: [], top_losers: [],
} as unknown as Overview;

const person = (label: string, net_worth: string | null, share_pct: string | null) => ({
  pan_id: `id-${label}`, label, holdings_count: 1, net_worth, share_pct,
  net_worth_quality: net_worth ? EXACT : { ...EXACT, state: "unknown", label: "No price", note: "Sync prices.", reasons: [{ code: "x", label: "No price", note: "n", count: 1, value: null, value_unknown: true, link_path: null }] },
  total_gain: null, total_gain_pct: null, gain_quality: EXACT,
  xirr_pct: null, xirr_annualised: true, xirr_quality: EXACT,
  trend: [{ as_of: "2026-01-01", value: "10.00" }, { as_of: "2026-12-28", value: "20.00" }],
});

let answers: Record<string, unknown>;
const fetched: string[] = [];

beforeEach(() => {
  localStorage.clear();
  fetched.length = 0;
  answers = {
    "/api/contributions": {
      total: { split: null, sip_pct: null, lump_sum_pct: null, us_purchases_without_deposits: [] },
      mutual_funds: null, us_deposits: null, us_deposits_errors: [],
    },
    "/api/realized-profit": { fys: [], current_fy: "2026-27", classes: [], total: null, holdings: [], stt_inr: null },
    "/api/summary-v2": {
      people: [person("Asha", "400000.00", "100.0"), person("Ravi", null, null)],
      bank_holders: [{ label: "Ravi HUF", net_worth: "5000.00", share_pct: "1.2" }],
      no_owner_net_worth: null,
      asset_type_filters: { "Made-up Metals": "some_filter" },
    },
    "/api/meta": { pending_review_count: 0, other_alert_count: 0 },
    "/api/bank/reconcile": { total: { to_look_at: 0 } },
    "/api/holdings": [],
    "/api/us-wallet": { wallets: [], total: null, total_inr: null, errors: [] },
  };
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input);
    fetched.push(url);
    const answer = answers[url.split("?")[0]];
    return answer === undefined
      ? new Response(JSON.stringify({ detail: "Made-up failure" }), { status: 500 })
      : new Response(JSON.stringify(answer), { status: 200, headers: { "Content-Type": "application/json" } });
  }));
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const actions = {
  onSelectBucket: vi.fn(), onNavigate: vi.fn(), onSelectPeriod: vi.fn(),
  onEnterSample: vi.fn(), onDismissNote: vi.fn(),
};
const props = (over: Partial<SummaryV2Props> = {}): SummaryV2Props => ({
  data: DATA, panId: "", bucket: "all", privacy: false, themeKey: "t", selectedPeriod: "1Y",
  ...actions, ...over,
});
const more = () => screen.getByRole("button", { name: "More" });

describe("SummaryV2", () => {
  it("lists the family and opens the holdings of the person pressed", async () => {
    render(<SummaryV2 {...props()} />);
    const card = await screen.findByRole("group", { name: "Ravi" });
    expect(card.textContent).toContain("—");
    expect(card.textContent).toContain("No price");
    expect(card.textContent).not.toContain("₹0");
    expect(within(card).getByRole("img", { name: "Ravi's net worth over the past year" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Show as table: By person" }));
    const people = screen.getByRole("table", { name: "By person" });
    const ravi = within(people).getByRole("button", { name: "Ravi: open Holdings" }).closest("tr");
    expect(ravi?.textContent).toContain("—");
    expect(ravi?.textContent).toContain("No price");
    expect(ravi?.textContent).not.toContain("₹0");
    fireEvent.click(within(people).getByRole("button", { name: "Asha: open Holdings" }));
    expect(actions.onNavigate).toHaveBeenCalledWith("holdings", { panId: "id-Asha" });
  });

  it("names the shares TWR leaves out until their split date is checked", async () => {
    const data = { ...DATA, twr_split_date_shares: [{ instrument_id: 7, name: "Made-up Split Co" }] };
    render(<SummaryV2 {...props({ data })} />);
    expect(screen.getByText(/Split date needs checking, so TWR leaves out/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Made-up Split Co" }));
    expect(actions.onNavigate).toHaveBeenCalledWith("holdings", { instrumentId: 7 });
  });

  it("says when a person has no past values, instead of drawing a line", async () => {
    const asha = { ...person("Asha", "400000.00", "100.0"), trend: [] };
    answers["/api/summary-v2"] = { people: [asha, person("Ravi", null, null)], no_owner_net_worth: null, asset_type_filters: {} };
    render(<SummaryV2 {...props()} />);
    const card = await screen.findByRole("group", { name: "Asha" });
    expect(within(card).getByText("No past values yet")).toBeTruthy();
    expect(within(card).queryByRole("img")).toBeNull();
  });

  it("draws the profit of each year with sales, oldest first", async () => {
    const period = (gain: string, unknown_count = 0) => ({
      inr: { gain, sale_value: "1.00", cost: "1.00", sale_count: 1, unknown_count }, native: null,
    });
    const row = {
      native_currency: null, lifetime: period("900.00"),
      by_fy: { "2026-27": period("1200.00", 1), "2024-25": period("-300.00") },
    };
    const sold = {
      fys: ["2026-27", "2024-25"], current_fy: "2026-27", classes: [], holdings: [], stt_inr: null,
      total: { key: "total", label: "Total", row, members: [] },
    };
    answers["/api/realized-profit"] = sold;
    const { rerender } = render(<SummaryV2 {...props()} />);
    const chart = await screen.findByRole("region", { name: "Profit on what you sold, by year" });
    await waitFor(() => expect(chart.textContent).toBe("FY 2024-25 −300 | FY 2026-27 1,200"));
    expect(screen.getByText(/\* Some sales are left out/)).toBeTruthy();
    rerender(<SummaryV2 {...props({ privacy: true })} />);
    expect(chart.textContent).toBe("FY 2024-25 ₹ ••••• | FY 2026-27 ₹ •••••");
  });

  it("has no people for one person", async () => {
    answers["/api/summary-v2"] = { people: [], no_owner_net_worth: null, asset_type_filters: {} };
    render(<SummaryV2 {...props({ panId: "id-Asha" })} />);
    await screen.findByText("Nothing needs your attention.");
    expect(screen.queryByRole("heading", { name: "By person" })).toBeNull();
    expect(fetched.every((url) => url === "/api/meta" || url.includes("id-Asha"))).toBe(true);
  });

  it("opens Holdings with the filter the server gives, and only where there is one", async () => {
    render(<SummaryV2 {...props()} />);
    fireEvent.click(await screen.findByRole("button", { name: "Made-up Metals: open Holdings" }));
    expect(actions.onSelectBucket).toHaveBeenCalledWith("some_filter");
    expect(actions.onNavigate).toHaveBeenCalledWith("holdings");
    expect(screen.queryByRole("button", { name: /^Cash/ })).toBeNull();
    expect(screen.getByRole("group", { name: "Cash" }).textContent).toContain("25.0%");
    fireEvent.click(screen.getByRole("button", { name: "Show as table: By asset type" }));
    expect(screen.getAllByRole("table", { name: "By asset type" })).toHaveLength(1);
  });

  it("lists only what needs doing, soonest deposit first, each with its link", async () => {
    answers["/api/meta"] = { pending_review_count: 1, other_alert_count: 2 };
    answers["/api/bank/reconcile"] = { total: { to_look_at: 4 } };
    answers["/api/holdings"] = [1, 2, 3, 4].map((instrument_id) => ({
      instrument_id, kind: "fixed_deposit", name: `Deposit ${instrument_id}`,
    }));
    const deposit = (maturity_date: string | null) => ({
      fixed_deposits: [{ account_id: 1, maturity_date, balance: "5000.00", projected_maturity_value: null }],
    });
    answers["/api/holdings/1"] = deposit("2027-03-28");
    answers["/api/holdings/2"] = deposit("2027-01-02");
    answers["/api/holdings/3"] = deposit("2027-03-29");
    answers["/api/holdings/4"] = deposit(null);
    const navigate = vi.fn();
    const data = {
      ...DATA, unpriced_count: 2,
      freshness_chips: [{ source_kind: "sync-nav", label: "Fund prices", stale: true }],
    } as Overview;
    render(
      <QualityUiContext.Provider value={{ navigate }}>
        <SummaryV2 {...props({ data, privacy: true })} />
      </QualityUiContext.Provider>
    );
    await screen.findByText(/Deposit 1/);
    const attention = screen.getByRole("heading", { name: "Needs attention" }).closest("section")!;
    const rows = within(attention).getAllByRole("listitem").map((li) => li.textContent);
    expect(rows).toHaveLength(7);
    expect(rows[0]).toContain("2 holdings have no price");
    expect(rows[1]).toContain("Fund prices");
    expect(rows[2]).toContain("4 things don't match between your bank and investments");
    expect(rows[3]).toContain("Deposit 2 matures on 2 Jan");
    expect(rows[3]).toContain("in 5 days");
    expect(rows[4]).toContain("in 90 days");
    expect(screen.getByText(/1 fixed deposit has no maturity date saved/)).toBeTruthy();
    expect(rows.join()).not.toMatch(/₹\s?\d/);
    fireEvent.click(screen.getByRole("button", { name: /See them/ }));
    expect(navigate).toHaveBeenCalledWith("/reconcile?view=bank");
  });

  it("says what it couldn't check, not that all is well", async () => {
    delete answers["/api/bank/reconcile"];
    delete answers["/api/summary-v2"];
    render(<SummaryV2 {...props()} />);
    expect(await screen.findByText(/Couldn't check bank matches/)).toBeTruthy();
    expect(await screen.findByText("Figures by person couldn't be loaded")).toBeTruthy();
    expect(screen.queryByText("Nothing needs your attention.")).toBeNull();
  });

  it("keeps More closed until asked, and remembers it", async () => {
    const { unmount } = render(<SummaryV2 {...props()} />);
    await screen.findByText("Nothing needs your attention.");
    expect(more().getAttribute("aria-expanded")).toBe("false");
    expect(fetched.some((url) => url.startsWith("/api/us-wallet"))).toBe(false);
    fireEvent.click(more());
    await screen.findByText("Up the most");
    unmount();
    render(<SummaryV2 {...props()} />);
    expect(more().getAttribute("aria-expanded")).toBe("true");
    await screen.findByText("Up the most");
  });

  it("offers the first steps when there is nothing yet, and asks for no figures", async () => {
    render(<SummaryV2 {...props({ data: { ...DATA, holdings_count: 0 } })} />);
    expect(screen.queryByText("Needs attention")).toBeNull();
    expect(await screen.findByRole("link", { name: /Import & export/ })).toBeTruthy();
    expect(fetched.some((url) => url.startsWith("/api/summary-v2"))).toBe(false);
  });
});

describe("an empty view", () => {
  const empty = { ...DATA, holdings_count: 0 };

  it.each([
    [{ bucket: "nps" }, "No NPS holdings in this view yet"],
    [{ panId: "id-Asha", hasAccounts: true }, "No holdings in this view yet"],
  ])("says so instead of showing the first steps: %o", async (over, title) => {
    render(<SummaryV2 {...props({ data: empty, ...over })} />);
    expect(await screen.findByRole("heading", { name: title })).toBeTruthy();
  });
});

describe("the version switch", () => {
  const New: React.FC = () => <p>New one</p>;
  const Original: React.FC = () => <p>Original one</p>;
  const Notes: React.FC = () => <p>A note</p>;
  const Screen = versioned("overview", New, Original, Notes);
  const DOLLARS: CurrencyView = { choice: "USD", usdRate: { rate: 90, date: "2026-12-24", source: "SBI" } };

  it("starts on the new screen and remembers the original", () => {
    const { unmount } = render(<Screen />);
    expect(screen.getByText("New one")).toBeTruthy();
    expect(screen.queryByText("A note")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Show original screen" }));
    expect(screen.getByText("Original one")).toBeTruthy();
    expect(screen.getByText("A note")).toBeTruthy();
    unmount();
    render(<Screen />);
    fireEvent.click(screen.getByRole("button", { name: "Show new screen" }));
    expect(screen.getByText("New one")).toBeTruthy();
  });

  it("switches from quick jump, also while the page is open", async () => {
    render(<Screen />);
    const go = vi.fn();
    const [item] = screenSwitchItems(go);
    expect(item.label).toBe("Show original screen: Summary");
    item.onSelect();
    expect(go).toHaveBeenCalledWith("/overview");
    await waitFor(() => expect(screen.getByText("Original one")).toBeTruthy());
    expect(screenSwitchItems(go)[0].label).toBe("Show new screen: Summary");
  });

  it("keeps the original in rupees and says so", () => {
    localStorage.setItem("chavanni_screen_overview", "original");
    render(
      <CurrencyContext.Provider value={DOLLARS}>
        <Screen />
      </CurrencyContext.Provider>
    );
    expect(screen.getByText("The original screen shows amounts in rupees.")).toBeTruthy();
  });

  it("explains on the original what our server counts differently", () => {
    const data = { us_wallet_value: "9000.00", us_cashflow_basis: "deposits" } as unknown as Overview;
    const { container, rerender } = render(<OriginalSummaryNotes data={data} privacy={false} />);
    expect(container.textContent).toContain("Net worth includes ₹9,000 of cash at US brokers");
    expect(container.textContent).toContain("Monthly cashflows count what was sent");
    rerender(<OriginalSummaryNotes data={data} privacy />);
    expect(container.textContent).not.toContain("9,000");
    rerender(<OriginalSummaryNotes data={{} as Overview} privacy={false} />);
    expect(container.textContent).toBe("");
  });
});
