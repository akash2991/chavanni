import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import type { components } from "../../api/schema";
import { NO_DATA, YEAR } from "../testRange";
import { SummaryV2, type SummaryV2Props } from "./SummaryV2";

vi.mock("../../charts/LedgerChart", () => ({
  LedgerChart: ({ title, tableRows }: { title: string; tableRows: string[][] }) => (
    <section aria-label={title}>{tableRows.map((row) => row.join(" ")).join(" | ")}</section>
  ),
}));
vi.mock("../../components/overview/UpdateNotice", () => ({ UpdateNotice: () => null }));

type Overview = components["schemas"]["OverviewResponse"];

// Their first load takes longer than a test waits on a busy computer.
beforeAll(async () => {
  await Promise.all([import("../components/MoreCards"), import("../components/FlowCharts")]);
}, 60_000);

const EXACT = { state: "exact", label: "Exact", note: null, link_path: null, reasons: [] };
const DATA = {
  as_of: "2026-12-28", scope_label: "Family", holdings_count: 3,
  net_worth: "400000.00", net_worth_quality: EXACT,
  day_change: null, day_change_pct: null, day_change_quality: EXACT, day_change_holdings_count: 0,
  total_gain: "50000.00", total_gain_pct: "25.0", total_invested: "200000.00", gain_cost: "200000.00", gain_quality: EXACT,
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
    "/api/cashflows": { range: NO_DATA, months: [], net: null, us_cashflow_basis: null, us_cashflow_errors: [] },
    "/api/contributions": {
      range: NO_DATA,
      total: { split: null, sip_pct: null, lump_sum_pct: null, us_purchases_without_deposits: [] },
      mutual_funds: null, us_deposits: null, us_deposits_errors: [],
    },
    "/api/realized-profit": { range: NO_DATA, partial_fy: null, fys: [], current_fy: "2026-27", classes: [], total: null, holdings: [], stt_inr: null },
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
  onSelectBucket: vi.fn(), onNavigate: vi.fn(),
  onEnterSample: vi.fn(), onDismissNote: vi.fn(),
};
const props = (over: Partial<SummaryV2Props> = {}): SummaryV2Props => ({
  data: DATA, panId: "", bucket: "all", privacy: false, themeKey: "t", range: { period: "1Y", setPeriod: vi.fn() },
  ...actions, ...over,
});
const more = () => screen.getByRole("button", { name: "More" });

describe("SummaryV2", () => {
  it("names the shares TWR leaves out until their split date is checked", async () => {
    const data = { ...DATA, twr_split_date_shares: [{ instrument_id: 7, name: "Made-up Split Co" }] };
    render(<SummaryV2 {...props({ data })} />);
    expect(screen.getByText(/Split date needs checking, so TWR leaves out/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Made-up Split Co" }));
    expect(actions.onNavigate).toHaveBeenCalledWith("holdings", { instrumentId: 7 });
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
      range: YEAR, partial_fy: null,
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

  it("asks only for one person's figures when one is chosen", async () => {
    answers["/api/summary-v2"] = { people: [], no_owner_net_worth: null, asset_type_filters: {}, asset_type_splits: {} };
    render(<SummaryV2 {...props({ panId: "id-Asha" })} />);
    await screen.findByRole("group", { name: "Total liquids" });
    expect(screen.queryByRole("heading", { name: "By person" })).toBeNull();
    expect(fetched.every((url) => url.includes("id-Asha"))).toBe(true);
  });

  it("has no figures by person, which the person picker gives", async () => {
    render(<SummaryV2 {...props()} />);
    await screen.findByRole("button", { name: "Made-up Metals: show what it is made of" });
    expect(screen.queryByRole("heading", { name: "By person" })).toBeNull();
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
    await screen.findByRole("button", { name: "Made-up Metals: show what it is made of" });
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
    expect(total.textContent).toContain("Incomplete · 1 old balance");
    fireEvent.click(within(total).getByRole("button", { name: "Explain total liquids" }));
    expect(document.body.textContent).toContain("It includes 1, the oldest from 31 Mar");
    expect(document.body.textContent).toContain("Sample Bank ••2222 has no statement");
    fireEvent.click(screen.getByRole("button", { name: "Bank: show each person's" }));
    const bank = screen.getByRole("region", { name: "Bank, by person" });
    expect(bank.textContent).toContain("Made Up HUF₹50,000");
    expect(bank.textContent).toContain("Sample Bank ••2222—No statement");
    expect(bank.textContent).toMatch(/Updated 31 Mar.*Old/);
    // Dollars, with the rupees that the total counts.
    const wallet = screen.getByRole("group", { name: "US wallet" }).textContent;
    expect(wallet).toContain("$100.00");
    expect(wallet).toContain("₹9,000");
    fireEvent.click(screen.getByRole("button", { name: "US wallet: show each person's" }));
    expect(screen.queryByRole("region", { name: "Bank, by person" })).toBeNull();
    expect(screen.getByRole("region", { name: "US wallet, by person" }).textContent).toBe("Asha$100.00");
    const none = screen.getByRole("group", { name: "Liquid mutual funds" }).textContent;
    expect(none).toContain("No liquid, overnight or money market fund.");
    expect(none).not.toContain("₹0");
    fireEvent.click(screen.getByRole("button", { name: "Show as table: Liquids" }));
    const row = within(screen.getByRole("table", { name: "Liquids" })).getByText("Made Up HUF").closest("tr");
    expect(row?.textContent).toContain("None");
    expect(screen.getByText(/Incomplete · 1 old balance/)).toBeTruthy();
    // Bank money has no asset type.
    rerender(<SummaryV2 {...props({ bucket: "nps" })} />);
    expect(screen.queryByRole("heading", { name: "Liquids" })).toBeNull();
  });

  it("opens recent activity from its own tab, by day", async () => {
    const event = (id: number, trade_date: string, over: object = {}) => ({
      id, trade_date, event_type: "BUY", instrument_id: 40 + id, instrument_name: `Made-up Fund ${id}`, instrument_kind: "mutual_fund",
      account_label: "Folio 1", quantity: "10", amount: "1000.00", currency: "INR", statement_note: null, cost_known: true, ...over,
    });
    const data = {
      ...DATA,
      recent_events: [event(1, "2026-12-20"), event(2, "2026-12-20"), event(3, "2026-12-18", { event_type: "DIVIDEND", quantity: "0" })],
    } as unknown as SummaryV2Props["data"];
    render(<SummaryV2 {...props({ data })} />);
    fireEvent.click(await screen.findByRole("button", { name: "Recent activity" }));
    const panel = await screen.findByRole("dialog", { name: "Recent activity" });
    expect(within(panel).getAllByRole("heading", { level: 3 }).map((h) => h.textContent)).toEqual(["20 Dec", "18 Dec"]);
    expect(within(panel).getByRole("button", { name: /Made-up Fund 1/ }).textContent).toContain("₹1,000");
    fireEvent.click(within(panel).getByRole("button", { name: /Made-up Fund 3/ }));
    expect(actions.onNavigate).toHaveBeenLastCalledWith("holdings", { instrumentId: 43 });
    expect(screen.queryByRole("dialog", { name: "Recent activity" })).toBeNull();
  });

  it("says when a section couldn't be loaded", async () => {
    delete answers["/api/liquids"];
    delete answers["/api/summary-v2"];
    render(<SummaryV2 {...props()} />);
    expect(await screen.findByText("Liquids couldn't be loaded")).toBeTruthy();
    expect(await screen.findByText("Asset type details couldn't be loaded")).toBeTruthy();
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

  it("shows the net worth of someone with only a bank account", async () => {
    const bank = { value: "50000.00", old_value: null, accounts: [], starts: [], gaps: [] };
    const data = { ...empty, net_worth: "50000.00", bank };
    render(<SummaryV2 {...props({ data, panId: "id-Asha", hasAccounts: true })} />);
    expect((await screen.findAllByText("₹50,000")).length).toBeGreaterThan(0);
    expect(screen.queryByText("No holdings in this view yet")).toBeNull();
  });
});
