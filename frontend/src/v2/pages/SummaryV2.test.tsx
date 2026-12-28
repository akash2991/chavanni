import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { components } from "../../api/schema";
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

const part = (over: object) => ({
  pan_id: null, instrument_id: null, market_value: null, share_pct: null,
  unrealized_gain: null, unrealized_gain_pct: null, ...over,
});
const SPLITS = {
  "Made-up Metals": {
    by: "person", no_owner_value: null,
    parts: [
      part({ pan_id: "id-Asha", label: "Asha", market_value: "200000.00", share_pct: "66.7", unrealized_gain: "5000.00", unrealized_gain_pct: "2.6" }),
      part({ pan_id: "id-Ravi", label: "Ravi", market_value: "100000.00", share_pct: "33.3" }),
    ],
  },
  Cash: { by: "holding", no_owner_value: null, parts: [part({ instrument_id: 9, label: "Made-up Cash", market_value: "100000.00", share_pct: "100.0" })] },
};
const amount = (value: string | null, native_value: string | null = null, complete = true) => ({ value, native_value, complete });
const LIQUIDS = {
  total: amount("70000.00", null, false),
  bank: amount("61000.00", null, false), us_wallet: amount("9000.00", "100.00"), liquid_funds: null,
  owners: [
    { id: "id-Asha", label: "Asha", bank: amount("11000.00", null, false), us_wallet: amount("9000.00", "100.00"), liquid_funds: null, total: amount("20000.00", null, false) },
    { id: "huf:made up", label: "Made Up HUF", bank: amount("50000.00"), us_wallet: null, liquid_funds: null, total: amount("50000.00") },
  ],
  bank_accounts: [
    { id: 1, label: "Sample Bank ••1111", owner_id: "id-Asha", balance: "11000.00", as_of: "2026-12-20", old: false },
    { id: 2, label: "Sample Bank ••2222", owner_id: "id-Asha", balance: null, as_of: null, old: false },
    { id: 3, label: "Sample Bank ••3333", owner_id: "huf:made up", balance: "50000.00", as_of: "2026-03-31", old: true },
  ],
  old_count: 1, oldest: "2026-03-31", missing: ["Sample Bank ••2222 has no statement"],
};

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
      asset_type_splits: SPLITS,
    },
    "/api/liquids": LIQUIDS,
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
    answers["/api/summary-v2"] = { people: [asha, person("Ravi", null, null)], no_owner_net_worth: null, asset_type_filters: {}, asset_type_splits: {} };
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
    answers["/api/summary-v2"] = { people: [], no_owner_net_worth: null, asset_type_filters: {}, asset_type_splits: {} };
    render(<SummaryV2 {...props({ panId: "id-Asha" })} />);
    await screen.findByRole("group", { name: "Total liquids" });
    expect(screen.queryByRole("heading", { name: "By person" })).toBeNull();
    expect(fetched.every((url) => url.includes("id-Asha"))).toBe(true);
  });

  it("splits an asset type across the family and opens Holdings for one person", async () => {
    render(<SummaryV2 {...props()} />);
    fireEvent.click(await screen.findByRole("button", { name: "Made-up Metals: show what it is made of" }));
    expect(document.activeElement?.textContent).toBe("Made-up Metals");
    const table = await screen.findByRole("table", { name: "Made-up Metals, by person" });
    const asha = within(table).getByText("Asha").closest("tr")?.textContent;
    expect(asha).toContain("₹2,00,000");
    expect(asha).toContain("66.7%");
    expect(asha).toContain("+₹5,000");
    expect(within(table).getByText("Ravi").closest("tr")?.textContent).toContain("—");
    fireEvent.click(within(table).getByRole("button", { name: "Asha: open Made-up Metals in Holdings" }));
    expect(actions.onSelectBucket).toHaveBeenLastCalledWith("some_filter");
    expect(actions.onNavigate).toHaveBeenLastCalledWith("holdings", { panId: "id-Asha" });
    fireEvent.click(screen.getByRole("button", { name: "← All asset types" }));
    expect(document.activeElement?.getAttribute("aria-label")).toBe("Made-up Metals: show what it is made of");
    fireEvent.click(screen.getByRole("button", { name: "Cash: show what it is made of" }));
    fireEvent.click(within(await screen.findByRole("table", { name: "Cash, by holding" })).getByRole("button", { name: "Made-up Cash" }));
    expect(actions.onNavigate).toHaveBeenLastCalledWith("holdings", { instrumentId: 9 });
  });

  it("names a part of the ring that is pointed at or focused, and opens the one pressed", async () => {
    const { rerender } = render(<SummaryV2 {...props()} />);
    await screen.findByRole("group", { name: "Ravi" });
    const ring = screen.getByRole("img", { name: /^Ring chart of each asset type/ });
    const middle = () => ring.parentElement?.textContent;
    const [metals, cash] = ring.querySelectorAll("circle");
    expect(middle()).toContain("Net worth");
    fireEvent.pointerEnter(metals);
    expect(middle()).toBe("Made-up Metals₹3,00,00075.0%");
    expect(cash.getAttribute("opacity")).not.toBe("1");
    fireEvent.pointerLeave(ring);
    expect(middle()).toContain("Net worth");
    fireEvent.focus(screen.getByRole("button", { name: "Cash: show what it is made of" }));
    expect(middle()).toContain("Cash");
    fireEvent.click(metals);
    expect(await screen.findByRole("table", { name: "Made-up Metals, by person" })).toBeTruthy();
    rerender(<SummaryV2 {...props({ privacy: true })} />);
    expect(document.body.textContent).not.toMatch(/[₹$]\s?\d/);
    fireEvent.click(metals);
    expect(screen.queryByRole("table", { name: "Made-up Metals, by person" })).toBeNull();
  });

  it("adds up liquid money, and says what is old, missing or simply not there", async () => {
    const { rerender } = render(<SummaryV2 {...props()} />);
    const total = await screen.findByRole("group", { name: "Total liquids" });
    expect(total.textContent).toContain("₹70,000");
    expect(total.textContent).toContain("Includes 1 old bank balance, the oldest from 31 Mar");
    expect(total.textContent).toContain("Sample Bank ••2222 has no statement");
    const bank = screen.getByRole("group", { name: "Bank" });
    expect(bank.textContent).toContain("Made Up HUF₹50,000");
    expect(bank.textContent).toContain("Sample Bank ••2222—No statement");
    expect(bank.textContent).toMatch(/Updated 31 Mar.*Old/);
    expect(screen.getByRole("group", { name: "US wallet" }).textContent).toContain("$100.00");
    const none = screen.getByRole("group", { name: "Liquid mutual funds" }).textContent;
    expect(none).toContain("No liquid, overnight or money market fund.");
    expect(none).not.toContain("₹0");
    fireEvent.click(screen.getByRole("button", { name: "Show as table: Liquids" }));
    const row = within(screen.getByRole("table", { name: "Liquids" })).getByText("Made Up HUF").closest("tr");
    expect(row?.textContent).toContain("None");
    expect(screen.getByText(/Includes 1 old bank balance/)).toBeTruthy();
    // Bank money has no asset type.
    rerender(<SummaryV2 {...props({ bucket: "nps" })} />);
    expect(screen.queryByRole("heading", { name: "Liquids" })).toBeNull();
  });

  it("says when a section couldn't be loaded", async () => {
    delete answers["/api/liquids"];
    delete answers["/api/summary-v2"];
    render(<SummaryV2 {...props()} />);
    expect(await screen.findByText("Liquids couldn't be loaded")).toBeTruthy();
    expect(await screen.findByText("Figures by person couldn't be loaded")).toBeTruthy();
  });

  it("keeps More closed until asked, and remembers it", async () => {
    const { unmount } = render(<SummaryV2 {...props()} />);
    await screen.findByRole("group", { name: "Total liquids" });
    expect(more().getAttribute("aria-expanded")).toBe("false");
    fireEvent.click(more());
    await screen.findByText("Up the most");
    unmount();
    render(<SummaryV2 {...props()} />);
    expect(more().getAttribute("aria-expanded")).toBe("true");
    await screen.findByText("Up the most");
    // Holdings has the wallet's breakup, and Attention the notes.
    expect(fetched.some((url) => url.startsWith("/api/us-wallet"))).toBe(false);
    expect(screen.queryByText("Worth knowing")).toBeNull();
  });

  it("offers the first steps when there is nothing yet, and asks for no figures", async () => {
    render(<SummaryV2 {...props({ data: { ...DATA, holdings_count: 0 } })} />);
    expect(screen.queryByText("By asset type")).toBeNull();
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
