import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { openPart } from "../testParts";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import type { components } from "../../api/schema";
import { CurrencyContext } from "../lib/currency";
import { NO_DATA, YEAR } from "../testRange";
import { SummaryV2, type SummaryV2Props } from "./SummaryV2";

vi.mock("../../charts/LedgerChart", () => ({
  LedgerChart: ({ title, tableRows, headerExtra }: { title: string; tableRows: string[][]; headerExtra?: React.ReactNode }) => (
    <>
      <section aria-label={title}>{tableRows.map((row) => row.join(" ")).join(" | ")}</section>
      {headerExtra}
    </>
  ),
}));
vi.mock("../../components/overview/UpdateNotice", () => ({ UpdateNotice: () => null }));

type Overview = components["schemas"]["OverviewResponse"];

// Their first load takes longer than a test waits on a busy computer.
beforeAll(async () => {
  await Promise.all([import("../components/MoreCards"), import("../components/FlowCharts"), import("../components/TypeDetail")]);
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
  asset_rows: [
    { label: "Made-up Gold", market_value: "400000.00", pct: "100.0", unrealized_gain: null, quality: EXACT },
    { label: "Mix not known", market_value: null, pct: null, unrealized_gain: null, quality: EXACT },
  ],
  investment_rows: [
    { label: "Made-up Metals", market_value: "300000.00", pct: "75.0", unrealized_gain: null, quality: EXACT },
    { label: "Cash", market_value: "100000.00", pct: "25.0", unrealized_gain: null, quality: EXACT },
  ],
  freshness_chips: [], risk_notes: [], recent_events: [], top_holdings: [], top_gainers: [], top_losers: [], market_cap_eligible_count: 1, market_cap_unpriced_count: 0,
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
const made = (label: string, market_value: string | null, share_pct: string | null, holdings: object[] = []) => ({
  label, market_value, share_pct, native_currency: null, native_market_value: null, holdings,
});
const TYPES = {
  "Made-up Metals": {
    filter: "some_filter",
    parts: [made("Made-up Gold", "250000.00", "83.3"), made("Made-up Silver", "50000.00", "16.7")],
    split: {
      by: "person", no_owner_value: null,
      parts: [
        part({ pan_id: "id-Asha", label: "Asha", market_value: "200000.00", share_pct: "66.7", unrealized_gain: "5000.00", unrealized_gain_pct: "2.6" }),
        part({ pan_id: "id-Ravi", label: "Ravi", market_value: "100000.00", share_pct: "33.3" }),
      ],
    },
  },
  Cash: {
    filter: null,
    parts: [made("Liquid", "100000.00", "100.0")],
    split: { by: "holding", no_owner_value: null, parts: [part({ instrument_id: 9, label: "Made-up Cash", market_value: "100000.00", share_pct: "100.0" })] },
  },
};
const coins = Array.from({ length: 7 }, (_, i) =>
  part({ instrument_id: 20 + i, label: `Made-up coin ${i + 1}`, market_value: "10000.00", share_pct: "2.5" }));
const ASSETS = {
  "Made-up Gold": {
    filter: "gold", split: null,
    parts: [
      made("Indian stocks & ETFs", "200000.00", "50.0", [part({ instrument_id: 11, label: "GOLDSAMPLE", market_value: "200000.00", share_pct: "50.0", unrealized_gain: "7000.00", unrealized_gain_pct: "3.6" })]),
      made("Mutual funds", "130000.00", "32.5", [part({ instrument_id: 12, label: "Sample Gold Fund", market_value: "130000.00", share_pct: "32.5" })]),
      made("Physical gold & silver", "70000.00", "17.5", coins),
    ],
  },
  "Mix not known": {
    filter: null, split: null,
    parts: [made("PMS", null, null, [part({ instrument_id: 13, label: "Sample PMS", note: "No price · What this PMS holds isn't recorded." })])],
  },
};
const OLD = { ...EXACT, state: "estimated", label: "Old bank balance", note: "Made-up note on the old balance.", reasons: [{ code: "bank_balance_old", label: "Old bank balance", note: "n", count: 1, value: null, value_unknown: false, link_path: null }] };
const CASH_ROW = { label: "Liquid", market_value: "70000.00", pct: "17.5", unrealized_gain: null, quality: OLD };
const CASH = {
  filter: null, split: null, group: { label: "Cash", parts: ["Bank accounts", "US wallet"], market_value: "70000.00", share_pct: "99.0" },
  parts: [
    { ...made("Bank accounts", "61000.00", "87.1", [
      part({ bank_account_id: 1, label: "Asha, Sample Bank ••1111", market_value: "11000.00", share_pct: "15.7", as_of: "2026-12-20", old: false }),
      part({ bank_account_id: 2, label: "Asha, Sample Bank ••2222", note: "No statement yet" }),
      part({ bank_account_id: 3, label: "Made Up HUF, Sample Bank ••3333", market_value: "50000.00", share_pct: "71.4", as_of: "2026-03-31", old: true }),
    ]), quality: OLD },
    { ...made("US wallet", "9000.00", "12.9", [part({ instrument_id: 14, label: "Asha, Cash at Sample Broker", market_value: "9000.00", share_pct: "12.9", native_currency: "USD", native_market_value: "100.00" })]),
      native_currency: "USD", native_market_value: "100.00", quality: EXACT },
  ],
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
      investment_types: TYPES,
      assets: ASSETS,
    },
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
  onEnterSample: vi.fn(), onDismissNote: vi.fn(), onDataChanged: vi.fn(async () => {}),
};
const props = (over: Partial<SummaryV2Props> = {}): SummaryV2Props => ({
  data: DATA, panId: "", bucket: "all", privacy: false, themeKey: "t", range: { period: "1Y", setPeriod: vi.fn() },
  ...actions, ...over,
});
/** The one section shows the other way to add up the same money. */
const byAsset = () => fireEvent.click(within(screen.getByLabelText("Group by")).getByText("Asset type"));

describe("SummaryV2", () => {
  it("names the shares TWR leaves out until their split date is checked", async () => {
    const data = { ...DATA, twr_split_date_shares: [{ instrument_id: 7, name: "Made-up Split Co" }] };
    render(<SummaryV2 {...props({ data })} />);
    expect(screen.getByText(/Split date needs checking, so TWR leaves out/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Made-up Split Co" }));
    expect(actions.onNavigate).toHaveBeenCalledWith("holdings", { instrumentId: 7 });
  });

  it("says which entered values a return is between, when that is longer than the period", async () => {
    const steps = [
      { instrument_id: 7, name: "Sample PMS", known_on: "2025-11-01", next_on: "2026-12-10" },
      { instrument_id: 8, name: "Sample Coins", known_on: "2025-11-02", next_on: null },
    ];
    render(<SummaryV2 {...props({ data: { ...DATA, twr_pct: "5.0", twr_long_steps: steps } })} />);
    const said = screen.getByText(/Not measured for this period alone/).textContent;
    expect(said).toMatch(/Sample PMS, .*1 Nov 2025 to 10 Dec.*; Sample Coins, .*since 2 Nov 2025/);
  });

  it("draws the profit of each year with sales, oldest first", async () => {
    const period = (gain: string, unknown_count = 0) => ({
      inr: { gain, sale_value: "1.00", cost: "1.00", sale_count: 1, unknown_count, before_charges_count: 0 }, native: null,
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
    answers["/api/cashflows"] = { ...(answers["/api/cashflows"] as object), range: YEAR };
    const { rerender } = render(<SummaryV2 {...props()} />);
    openPart("Money in and out");
    // One chart at a time: the switch has the other.
    fireEvent.click(await screen.findByRole("button", { name: "Realized profit" }));
    expect(screen.queryByRole("region", { name: /^Invested and taken out/ })).toBeNull();
    const chart = await screen.findByRole("region", { name: "Realized profit and loss, by year" });
    await waitFor(() => expect(chart.textContent).toBe("FY 2024-25 −300 | FY 2026-27 1,200"));
    expect(screen.getByText(/\* Some sales are left out/)).toBeTruthy();
    rerender(<SummaryV2 {...props({ privacy: true })} />);
    expect(chart.textContent).toBe("FY 2024-25 ₹ ••••• | FY 2026-27 ₹ •••••");
  });

  it("has net worth by year in the same chart, asks for it only then, and remembers the choice", async () => {
    answers["/api/net-worth-by-year"] = { current_year: "2026", years: [{ year: "2026", net_worth: "400000.00", added: null, first_counted: "0.00" }] };
    const { unmount } = render(<SummaryV2 {...props()} />);
    expect(screen.getByRole("region", { name: "Net worth over time" })).toBeTruthy();
    expect(fetched.some((url) => url.startsWith("/api/net-worth-by-year"))).toBe(false);
    fireEvent.click(within(screen.getByRole("group", { name: "Show" })).getByRole("button", { name: "By year" }));
    const chart = await screen.findByRole("region", { name: "Net worth by year" });
    await waitFor(() => expect(chart.textContent).toContain("2026 so far 4,00,000"));
    expect(screen.queryByRole("region", { name: "Net worth over time" })).toBeNull();
    unmount();
    render(<SummaryV2 {...props()} />);
    fireEvent.click(await screen.findByRole("button", { name: "Value" }));
    expect(screen.getByRole("region", { name: "Net worth over time" })).toBeTruthy();
  });

  it("offers no profit chart when nothing was ever sold", async () => {
    answers["/api/cashflows"] = { ...(answers["/api/cashflows"] as object), range: YEAR };
    render(<SummaryV2 {...props()} />);
    openPart("Money in and out");
    await screen.findByRole("region", { name: /^Invested and taken out/ });
    await waitFor(() => expect(screen.queryByRole("button", { name: "Realized profit" })).toBeNull());
  });

  it("has no card or chart for money that never moved", async () => {
    render(<SummaryV2 {...props()} />);
    await waitFor(() => {
      expect(screen.queryByRole("region", { name: "Sold and put in" })).toBeNull();
      expect(screen.queryByRole("region", { name: /^Invested and taken out/ })).toBeNull();
    });
    expect(screen.queryByText(/under this filter/)).toBeNull();
  });

  it("asks only for one person's figures when one is chosen", async () => {
    answers["/api/summary-v2"] = { people: [], no_owner_net_worth: null, investment_types: {}, assets: {} };
    render(<SummaryV2 {...props({ panId: "id-Asha" })} />);
    await waitFor(() => expect(fetched.some((url) => url.startsWith("/api/summary-v2"))).toBe(true));
    expect(screen.queryByRole("heading", { name: "By person" })).toBeNull();
    // The plan is the family's, whoever is chosen.
    expect(fetched.every((url) => url.includes("id-Asha") || url === "/api/planning" || url === "/api/todo")).toBe(true);
  });

  it("has no figures by person, which the person picker gives", async () => {
    render(<SummaryV2 {...props()} />);
    await screen.findByRole("button", { name: "Made-up Metals: show what it is made of" });
    expect(screen.queryByRole("heading", { name: "By person" })).toBeNull();
  });

  it("splits an investment type by asset and across the family and opens Holdings for one person", async () => {
    render(<SummaryV2 {...props()} />);
    fireEvent.click(await screen.findByRole("button", { name: "Made-up Metals: show what it is made of" }));
    expect(document.activeElement?.textContent).toBe("Made-up Metals");
    const table = await screen.findByRole("table", { name: "Made-up Metals, by person" });
    expect(screen.getByRole("list", { name: "Made-up Metals, by asset" }).textContent).toContain("Made-up Silver16.7%₹50,000");
    const asha = within(table).getByText("Asha").closest("tr")?.textContent;
    expect(asha).toContain("₹2,00,000");
    expect(asha).toContain("66.7%");
    expect(asha).toContain("+₹5,000");
    expect(within(table).getByText("Ravi").closest("tr")?.textContent).toContain("—");
    fireEvent.click(within(table).getByRole("button", { name: "Asha: open Made-up Metals in Holdings" }));
    expect(actions.onSelectBucket).toHaveBeenLastCalledWith("some_filter");
    expect(actions.onNavigate).toHaveBeenLastCalledWith("holdings", { panId: "id-Asha" });
    fireEvent.click(screen.getByRole("button", { name: "← All investment types" }));
    expect(document.activeElement?.getAttribute("aria-label")).toBe("Made-up Metals: show what it is made of");
    fireEvent.click(screen.getByRole("button", { name: "Cash: show what it is made of" }));
    // One asset needs no list.
    expect((await screen.findByText(/all of it is/)).textContent).toBe("By asset type: all of it is Liquid.");
    fireEvent.click(within(await screen.findByRole("table", { name: "Cash, by holding" })).getByRole("button", { name: "Made-up Cash" }));
    expect(actions.onNavigate).toHaveBeenLastCalledWith("holdings", { instrumentId: 9 });
  });

  it("opens gold to how it is held, with the holdings under each", async () => {
    const { rerender } = render(<SummaryV2 {...props()} />);
    expect(screen.queryByRole("button", { name: /^Made-up Gold/ })).toBeNull();
    byAsset();
    expect(screen.queryByRole("button", { name: /^Made-up Metals/ })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Made-up Gold: show what it is made of" }));
    const table = await screen.findByRole("table", { name: "Made-up Gold, by investment type" });
    const parts = within(table).getAllByRole("rowheader").map((th) => th.closest("tr")?.textContent);
    expect(parts).toEqual([
      expect.stringMatching(/^Indian stocks & ETFs₹2,00,000.*50\.0%/),
      expect.stringMatching(/^Mutual funds₹1,30,000.*32\.5%/),
      expect.stringMatching(/^Physical gold & silver₹70,000.*17\.5%/),
    ]);
    expect(within(table).getByText("GOLDSAMPLE").closest("tr")?.textContent).toContain("+₹7,000");
    fireEvent.click(within(table).getByRole("button", { name: "Sample Gold Fund" }));
    expect(actions.onNavigate).toHaveBeenLastCalledWith("holdings", { instrumentId: 12 });
    // A long list opens on request.
    expect(within(table).queryByText("Made-up coin 6")).toBeNull();
    fireEvent.click(within(table).getByRole("button", { name: "Physical gold & silver: show 2 more" }));
    expect(within(table).getByText("Made-up coin 7")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Open in Holdings →" }));
    expect(actions.onSelectBucket).toHaveBeenLastCalledWith("gold");
    rerender(<SummaryV2 {...props({ privacy: true })} />);
    expect(table.textContent).not.toMatch(/[₹$]\s?\d/);
    fireEvent.click(screen.getByRole("button", { name: "← All assets" }));
    expect(document.activeElement?.getAttribute("aria-label")).toBe("Made-up Gold: show what it is made of");
  });

  it("closes what is open when the grouping changes, and remembers the choice", async () => {
    const { unmount } = render(<SummaryV2 {...props()} />);
    fireEvent.click(await screen.findByRole("button", { name: "Made-up Metals: show what it is made of" }));
    await screen.findByRole("table", { name: "Made-up Metals, by person" });
    byAsset();
    expect(screen.queryByRole("table", { name: "Made-up Metals, by person" })).toBeNull();
    expect(screen.getByRole("table", { name: "By asset type" }).textContent).toContain("Made-up Gold");
    unmount();
    render(<SummaryV2 {...props()} />);
    expect(screen.getByRole("button", { name: "Made-up Gold: show what it is made of" })).toBeTruthy();
  });

  it("says why a mix or a value isn't known, and never shows zero", async () => {
    render(<SummaryV2 {...props()} />);
    byAsset();
    fireEvent.click(screen.getByRole("button", { name: "Mix not known: show what it is made of" }));
    const table = await screen.findByRole("table", { name: "Mix not known, by investment type" });
    expect(table.textContent).toContain("No price · What this PMS holds isn't recorded.");
    expect(table.textContent).toContain("—");
    expect(table.textContent).not.toContain("₹0");
    expect(screen.getByRole("button", { name: "Open all holdings →" })).toBeTruthy();
  });

  it("names a part of the ring that is pointed at or focused, and opens the one pressed", async () => {
    const { rerender } = render(<SummaryV2 {...props()} />);
    await screen.findByRole("button", { name: "Made-up Metals: show what it is made of" });
    const ring = screen.getByRole("img", { name: /^Ring chart of each investment type/ });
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
    fireEvent.click(screen.getByRole("img", { name: /^Ring chart/ }).querySelector("circle")!);
    expect(screen.queryByRole("table", { name: "Made-up Metals, by person" })).toBeNull();
  });

  it("has a bar for every type, with its gain, what is wrong with it, and the total", async () => {
    const rows = [
      { label: "Property", market_value: "390000.00", pct: "97.5", unrealized_gain: null, unrealized_gain_pct: null, quality: EXACT },
      { label: "Silver", market_value: "9200.00", pct: "2.3", unrealized_gain: "-9200.00", unrealized_gain_pct: "-50.0", quality: OLD },
      { label: "US wallet", market_value: "800.00", pct: "0.2", unrealized_gain: null, unrealized_gain_pct: null, quality: EXACT },
    ];
    render(<SummaryV2 {...props({ data: { ...DATA, investment_rows: rows } as unknown as Overview })} />);
    const table = await screen.findByRole("table", { name: "By investment type" });
    const row = (name: RegExp) => within(table).getByRole("row", { name });
    expect(row(/^Property/).textContent).toMatch(/₹3,90,000.*97\.5%.*—/);
    expect(row(/^Silver/).textContent).toContain("▼ −₹9,200 (−50.0%)");
    expect(row(/^Total/).textContent).toMatch(/₹4,00,000.*▲ \+₹50,000 \(\+25\.0%\)/);
    expect(within(table).getAllByRole("button", { name: /^Explain/ }).map((b) => b.getAttribute("aria-label"))).toEqual(["Explain Silver: Old bank balance"]);
    // The smallest part keeps room to be pressed, and pointing works both ways.
    const ring = screen.getByRole("img", { name: /^Ring chart/ });
    const slices = [...ring.querySelectorAll("circle")];
    expect(parseFloat(slices[2].getAttribute("stroke-dasharray")!)).toBeGreaterThan(0.5);
    fireEvent.pointerEnter(row(/^Silver/));
    expect(slices.map((c) => c.getAttribute("opacity"))).toEqual(["0.35", "1", "0.35"]);
    fireEvent.pointerEnter(slices[0]);
    expect(row(/^Property/).className).toContain("bg-surface-hover");
    // Anywhere on the row opens it, but not its warning.
    fireEvent.click(within(table).getByRole("button", { name: /^Explain Silver/ }));
    expect(screen.getByRole("table", { name: "By investment type" })).toBe(table);
    fireEvent.click(within(row(/^US wallet/)).getByText("0.2%"));
    expect(screen.queryByRole("table", { name: "By investment type" })).toBeNull();
    expect(document.activeElement?.textContent).toBe("US wallet");
  });

  const cashOpened = async (choice: "original" | "INR" | "USD") => {
    answers["/api/summary-v2"] = { people: [], bank_holders: [], no_owner_net_worth: null, investment_types: TYPES, assets: { ...ASSETS, "Liquid": CASH } };
    const data = { ...DATA, asset_rows: [...DATA.asset_rows, CASH_ROW] } as Overview;
    const screenOf = (privacy: boolean) => (
      <CurrencyContext.Provider value={{ choice, usdRate: { rate: 90, date: "2026-12-24", source: "SBI" } }}>
        <SummaryV2 {...props({ data, privacy })} />
      </CurrencyContext.Provider>
    );
    const { rerender } = render(screenOf(false));
    byAsset();
    const card = await screen.findByRole("button", { name: "Liquid: show what it is made of" });
    // Net worth depends on it, so the card says so before it is opened.
    expect(screen.getAllByRole("button", { name: /Old bank balance/ })).toHaveLength(1);
    fireEvent.click(card);
    const table = await screen.findByRole("table", { name: "Liquid, by investment type" });
    return { table, hide: () => rerender(screenOf(true)) };
  };

  it("opens Liquid to each bank account, wallet and fund, with what is old or missing", async () => {
    const { table, hide } = await cashOpened("original");
    expect(screen.queryByRole("heading", { name: "Liquids" })).toBeNull();
    expect(within(table).getByRole("button", { name: /Old bank balance/ })).toBeTruthy();
    const row = (name: RegExp) => within(table).getByRole("row", { name }).textContent;
    expect(row(/••1111/)).toMatch(/Updated 20 Dec(?!.*Old)/);
    expect(row(/••2222/)).toContain("No statement yet—");
    expect(row(/••3333/)).toMatch(/Updated 31 Mar.*Old.*₹50,000/);
    // Dollars, with the rupees that the total counts.
    expect(row(/^US wallet/)).toMatch(/\$100\.00.*₹9,000/);
    fireEvent.click(within(table).getByRole("button", { name: "Open Bank →" }));
    expect(actions.onNavigate).toHaveBeenCalledWith("bank");
    hide();
    expect(table.textContent).not.toMatch(/[₹$]\s?\d/);
    expect(table.textContent).not.toContain("1111");
  });

  it.each([
    ["INR", "₹9,000", "$"],
    ["USD", "$100.00", "₹"],
  ] as const)("shows cash in %s only when that is chosen", async (choice, wallet, other) => {
    const { table } = await cashOpened(choice);
    const text = within(table).getByRole("row", { name: /^US wallet/ }).textContent;
    expect(text).toContain(wallet);
    expect(text).not.toContain(other);
  });

  it("says when a section couldn't be loaded", async () => {
    delete answers["/api/summary-v2"];
    render(<SummaryV2 {...props()} />);
    expect(await screen.findByText("What each type and asset is made of couldn't be loaded")).toBeTruthy();
  });

  it("shows one part at a time under the net worth, and remembers which", async () => {
    const { unmount } = render(<SummaryV2 {...props()} />);
    await screen.findByRole("button", { name: "Made-up Metals: show what it is made of" });
    expect(screen.queryByText("Company size")).toBeNull();
    openPart("More");
    await screen.findByText("Company size");
    expect(screen.queryByRole("button", { name: "Made-up Metals: show what it is made of" })).toBeNull();
    expect(screen.getByRole("region", { name: "Net worth over time" })).toBeTruthy();
    unmount();
    render(<SummaryV2 {...props()} />);
    await screen.findByText("Company size");
    // Holdings has the wallet's breakup, and Attention the notes.
    expect(fetched.some((url) => url.startsWith("/api/us-wallet"))).toBe(false);
    expect(screen.queryByText("Worth knowing")).toBeNull();
  });

  it("compares with no index the types held for safety, whatever chart was last chosen", async () => {
    const { unmount } = render(<SummaryV2 {...props()} />);
    fireEvent.click(screen.getByRole("button", { name: "vs Nifty 50" }));
    await screen.findByRole("region", { name: "Growth compared with Nifty 50" });
    unmount();
    const { container, unmount: leave } = render(<SummaryV2 {...props({ bucket: "property" })} />);
    await screen.findByRole("region", { name: "Net worth over time" });
    expect(container.textContent).not.toMatch(/Nifty|S&P/);
    leave();
    render(<SummaryV2 {...props()} />);
    await screen.findByRole("region", { name: "Growth compared with Nifty 50" });
  });

  it("leaves out what can't apply to the type", async () => {
    const up = { instrument_id: 5, name: "Sample FD", market_value: "110.00", weight_pct: "100.0", unrealized_gain: "10.00", unrealized_gain_pct: "10.0" };
    const data = { ...DATA, market_cap_eligible_count: 0, top_gainers: [up], top_losers: [] } as unknown as SummaryV2Props["data"];
    const { unmount } = render(<SummaryV2 {...props({ data, bucket: "metals" })} />);
    openPart("More");
    await screen.findByText("Up the most");
    expect(screen.queryByText("Down the most")).toBeNull();
    unmount();
    render(<SummaryV2 {...props({ data, bucket: "fixed" })} />);
    // Nothing was sold or paid out either, so there is nothing more to open.
    await screen.findByText("Nothing more to show for this.");
    for (const title of ["Up the most", "Down the most", "Company size", "Top sectors"]) expect(screen.queryByText(title)).toBeNull();
  });

  it("offers the first steps when there is nothing yet, and asks for no figures", async () => {
    render(<SummaryV2 {...props({ data: { ...DATA, holdings_count: 0 } })} />);
    expect(screen.queryByText("What you own")).toBeNull();
    expect(await screen.findByRole("link", { name: /Import & export/ })).toBeTruthy();
    expect(fetched.some((url) => url.startsWith("/api/summary-v2"))).toBe(false);
  });
});

describe("an empty view", () => {
  const empty = { ...DATA, holdings_count: 0 };

  it.each([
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
