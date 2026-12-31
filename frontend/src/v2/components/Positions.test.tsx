import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { components } from "../../api/schema";
import { CurrencyContext, type CurrencyView } from "../lib/currency";
import type { FundType, Group, Holding, Person } from "./holdingFigures";
import { Positions } from "./Positions";

const EXACT = { state: "exact", label: "Exact", reasons: [] };
const usdRate = { rate: 90, date: "2026-12-24", source: "SBI" };
const VIEWS: Record<"original" | "INR" | "USD", CurrencyView> = {
  original: { choice: "original", usdRate },
  INR: { choice: "INR", usdRate },
  USD: { choice: "USD", usdRate },
};

const holding = (over: Partial<Holding>) =>
  ({
    kind: "equity", currency: "INR", isin: null, ticker: null, units: "10.0000", price_date: "2026-12-24",
    xirr_pct: null, xirr_annualised: true, unrealized_gain: null, cost_basis: null, avg_cost: null,
    latest_price: null, market_value: null, quality: EXACT, ...over,
  }) as unknown as Holding;

const US = holding({
  instrument_id: 1, name: "Test Corp", ticker: "TEST", currency: "USD", units: "10.0000",
  avg_cost: "8000", latest_price: "13500", cost_basis: "80000.00", market_value: "135000.00",
  unrealized_gain: "55000.00", unrealized_gain_pct: "68.8",
  native_avg_cost: "100.00", native_latest_price: "150.00", native_cost_basis: "1000.00",
  native_market_value: "1500.00", native_unrealized_gain: "500.00", native_unrealized_gain_pct: "50.0",
  fx_rate: "90.0000", fx_rate_date: "2026-12-24",
});
const FUND = holding({
  instrument_id: 2, name: "Sample Flexi Cap Fund", kind: "mutual_fund", plan_type: "regular",
  latest_price: "15", cost_basis: "5000.00", market_value: "4500.00", unrealized_gain: "-500.00",
  unrealized_gain_pct: "-10.0", price_date: "2026-12-22",
});
const DEPOSIT = holding({
  instrument_id: 3, name: "Sample Bank FD", kind: "fixed_deposit", cost_basis: "10000.00",
  market_value: "10355.50", unrealized_gain: "355.50", units: "1.0000",
});

const part = (label: string, over: Partial<Person>) =>
  ({
    pan_id: `id-${label}`, label, share_pct: "100.0", units: null, avg_cost: null, cost_basis: null,
    market_value: null, unrealized_gain: null, unrealized_gain_pct: null, native_avg_cost: null,
    native_cost_basis: null, native_market_value: null, native_unrealized_gain: null,
    native_unrealized_gain_pct: null, xirr_pct: null, xirr_annualised: true, xirr_note: null,
    deposit: null, ...over,
  }) as Person;

const ASHA = part("Asha Sample", {
  share_pct: "60.0", units: "6.00000000", avg_cost: "8000", cost_basis: "48000.00", market_value: "81000.00",
  unrealized_gain: "33000.00", unrealized_gain_pct: "68.8", native_avg_cost: "100.00",
  native_cost_basis: "600.00", native_market_value: "900.00", native_unrealized_gain: "300.00",
  native_unrealized_gain_pct: "50.0", xirr_pct: "12.5",
});
const RAVI = part("Ravi Sample", {
  share_pct: "40.0", units: "4.00000000", avg_cost: "8000", cost_basis: "32000.00", market_value: "54000.00",
  unrealized_gain: "22000.00", unrealized_gain_pct: "68.8", native_avg_cost: "100.00",
  native_cost_basis: "400.00", native_market_value: "600.00", native_unrealized_gain: "200.00",
  native_unrealized_gain_pct: "50.0",
});

const row = (id: number, people: Person[], over = {}) => ({
  instrument_id: id, has_units: true, units: "10.00000000", deposit: null, manager: null, fund_type: null, share_pct: null, people, gaps: {}, ...over,
});
const TERMS = { rate_pct: "7.1", maturity_date: "2030-01-31", principal: "10000.00", interest: "355.50" };
const XIRR = { pct: "12.5", annualised: true, multi_root_warning: false, left_out_count: 0 };
/** A total of no rows is never shown: these tests add their rows up. */
const NO_TOTALS = {
  count: 0, inr: { value: null, invested: null, gain: null, gain_pct: null }, native: null, native_currency: null,
  without_cost_count: 0, unpriced_count: 0,
};
const UNADDED = { totals: NO_TOTALS, principal: null, interest: null };
const US_GROUP: Group = {
  xirr: XIRR, spent_dollars_gain: null, ...UNADDED,
  id: "us_stocks", label: "US stocks & ETFs", prices_as_of: "2026-12-24", rows: [row(1, [ASHA, RAVI])],
};
const GROUPS: Group[] = [
  US_GROUP,
  { xirr: { ...XIRR, pct: "-3.0" }, spent_dollars_gain: null, ...UNADDED, id: "mutual_funds", label: "Mutual funds", prices_as_of: "2026-12-24", rows: [row(2, [part("Asha Sample", {})])] },
  {
    xirr: { ...XIRR, pct: null, left_out_count: 1 }, spent_dollars_gain: null, ...UNADDED, id: "fixed_deposits", label: "Fixed deposits", prices_as_of: null,
    rows: [row(3, [part("Ravi Sample", { deposit: TERMS })], { has_units: false, deposit: TERMS })],
  },
];

const onSelect = vi.fn();

async function show(
  options: {
    holdings?: Holding[]; groups?: Group[]; view?: CurrencyView; privacy?: boolean; panId?: string;
    types?: FundType[]; bucket?: string;
  } = {}
) {
  const { holdings = [US, FUND, DEPOSIT], groups = GROUPS, view = VIEWS.original } = options;
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ groups, fund_types: options.types ?? [], xirr: { ...XIRR, pct: "9.9", left_out_count: 1 } }))));
  const Page = ({ person = options.panId ?? "", held = holdings }: { person?: string; held?: Holding[] }) => {
    const [fundType, setFundType] = useState("all");
    return (
    <CurrencyContext.Provider value={view}>
      <Positions
        holdings={held}
        unmatchedSales={[]}
        panId={person}
        bucket={options.bucket ?? "all"}
        privacy={options.privacy ?? false}
        summary={null as components["schemas"]["HoldingsSummaryResponse"] | null}
        ownerByAccount={new Map()}
        filter="all"
        onFilter={vi.fn()}
        fundType={fundType}
        onFundType={setFundType}
        selectedInstrumentId={null}
        onSelectInstrument={onSelect}
      />
    </CurrencyContext.Provider>
    );
  };
  const result = render(<Page />);
  await screen.findByRole("table", { name: groups[0].label });
  /** Another person's holdings, with the filters left as they are. */
  const choosePerson = (person: string, held: Holding[], theirs: Group[], types: FundType[]) => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ groups: theirs, fund_types: types, xirr: XIRR }))));
    result.rerender(<Page person={person} held={held} />);
  };
  return { ...result, choosePerson };
}

const table = (name: string) => screen.getByRole("table", { name });
const card = (name: string) => screen.getByRole("group", { name });
const headings = (name: string) =>
  within(table(name)).getAllByRole("columnheader").map((h) => h.textContent);
const cells = (el: HTMLElement) => within(el).getAllByRole("cell").map((c) => c.textContent);
const openLines = () =>
  fireEvent.click(within(table("US stocks & ETFs")).getByRole("button", { name: /each person's part/ }));

// The prices below are of December 2026, and a date of another year shows its year.
beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"], now: new Date("2026-12-28T06:00:00Z") });
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  localStorage.clear();
  onSelect.mockReset();
});

describe("Positions", () => {
  it("names who holds a stock while closed, and opens to lines that add up to it", async () => {
    await show();
    const us = table("US stocks & ETFs");
    expect(within(us).getByText("TEST · 2 people")).toBeTruthy();
    expect(headings("US stocks & ETFs")).toEqual([
      "Holding", "Units", "Average price", "Price", "Invested", "Value", "Gain", expect.stringContaining("XIRR"), "Share",
    ]);
    // Nothing has to be opened to see what was paid.
    expect(cells(within(us).getByRole("row", { name: /^Test Corp/ })).slice(1, 6)).toEqual(["10.000", "$100.00", "$150.00", "$1,000.00", "$1,500.00"]);
    expect(within(us).queryAllByTestId("person-line")).toHaveLength(0);
    openLines();
    expect(onSelect).not.toHaveBeenCalled();
    const [asha, ravi] = within(us).getAllByTestId("person-line").map(cells);
    expect(asha).toEqual([
      "Asha Sample · 60.0% of this", "6.0000", "$100.00", "", "$600.00", "$900.00",
      "▲ +$300.00 +50.0%", "▲ +12.5% p.a.", "",
    ]);
    const amount = (text: string | null) => Number(text!.replace(/[^\d.]/g, ""));
    const whole = cells(within(us).getByRole("row", { name: /^Test Corp/ }));
    for (const column of [1, 4, 5]) expect(amount(asha[column]) + amount(ravi[column])).toBe(amount(whole[column]));
  });

  it("has a card per asset type, with the server's return, that goes to its holdings", async () => {
    await show();
    expect(card("XIRR").textContent).toContain("+9.9% p.a.");
    expect(card("XIRR").textContent).toContain("1 holding left out");
    const us = card("US stocks & ETFs");
    for (const text of ["$1,500.00", "90.1%", "+$500.00", "+12.5% p.a.", "1 holding"]) {
      expect(us.textContent).toContain(text);
    }
    expect(card("Fixed deposits").textContent).toContain("XIRR—");
    expect(card("Fixed deposits").textContent).toContain("1 not in XIRR");
    fireEvent.click(within(us).getByRole("button", { name: /go to its holdings/ }));
    expect(document.activeElement?.textContent).toBe("US stocks & ETFs (1)");
    fireEvent.click(screen.getByRole("button", { name: "Show as table: By investment type" }));
    expect(cells(within(table("By investment type")).getByRole("row", { name: /^Mutual funds/ }))).toEqual([
      "Mutual funds", "₹4,500", "3.0%", "▼ −₹500 −10.0%", "▼ −3.0% p.a.",
    ]);
  });

  it("keeps a flat that isn't valued yet out of the gain, and in the value and the cost", async () => {
    const flat = holding({ instrument_id: 4, name: "Sample Flat", kind: "custom", cost_basis: "6300.00", market_value: "6000.00" });
    const property = { ...GROUPS[1], id: "property", label: "Property", rows: [row(4, [])] };
    await show({ holdings: [FUND, flat], groups: [GROUPS[1], property] });
    const totals = within(screen.getByRole("region", { name: "Totals" }));
    expect(totals.getByRole("group", { name: "Value" }).textContent).toContain("₹10,500");
    expect(totals.getByRole("group", { name: "Invested" }).textContent).toContain("₹11,300");
    const gain = totals.getByRole("group", { name: "Gain, not sold yet" }).textContent;
    expect(gain).toContain("−₹500");
    expect(gain).toContain("−10.0%");
    expect(card("Property").textContent).not.toContain("300");
  });

  it("shows the server's totals of a whole group", async () => {
    const totals = { ...NO_TOTALS, count: 1, inr: { value: "1234567.00", invested: "1000000.00", gain: "234567.00", gain_pct: "23.4567" } };
    const group: Group = { ...GROUPS[2], totals, principal: "987654.00", interest: "4321.00" };
    await show({ holdings: [US, DEPOSIT], groups: [US_GROUP, group] });
    const deposits = () => screen.getByRole("region", { name: "Fixed deposits" }).textContent;
    expect(card("Fixed deposits").textContent).toContain("₹12,34,567");
    expect(deposits()).toContain("₹9,87,654");
  });

  it("says what the XIRR of cash has that its gain doesn't", async () => {
    const wallet = holding({ instrument_id: 9, name: "Sample US cash", kind: "custom", currency: "USD", market_value: "9000.00", cost_basis: "8000.00", unrealized_gain: "1000.00", us_wallet: true });
    const cash = (spent: string | null): Group[] => [
      US_GROUP,
      { id: "cash", label: "Cash", prices_as_of: null, xirr: { ...XIRR, pct: "-6.0" }, spent_dollars_gain: spent, ...UNADDED, rows: [row(9, [])] },
    ];
    await show({ holdings: [US, wallet], groups: cash("-2500.00"), view: VIEWS.INR });
    expect(card("Cash").textContent).toMatch(/\+₹1,000.*−6\.0%.*XIRR also has −₹2,500 on dollars already spent/);
    fireEvent.click(screen.getByRole("button", { name: /table/ }));
    expect(table("By investment type").textContent).toContain("XIRR also has −₹2,500 on dollars already spent");
    cleanup();
    await show({ holdings: [US, wallet], groups: cash("0.00"), view: VIEWS.INR });
    expect(card("Cash").textContent).not.toContain("already spent");
  });

  it("has no card per asset type when there is only one", async () => {
    await show({ holdings: [US], groups: [US_GROUP] });
    expect(screen.queryByRole("heading", { name: "By investment type" })).toBeNull();
  });

  it("names a single holder without a button, and nobody when one person is chosen", async () => {
    await show();
    const funds = table("Mutual funds");
    expect(within(funds).getByText(/^Asha/)).toBeTruthy();
    expect(within(funds).queryByRole("button", { name: /each person's part/ })).toBeNull();
    cleanup();
    await show({ panId: "id-Asha", groups: [{ ...US_GROUP, rows: [row(1, [])] }], holdings: [US] });
    expect(screen.queryByRole("button", { name: /each person's part/ })).toBeNull();
  });

  it("says so when the lines don't add up", async () => {
    const gaps = { native_market_value: "65.00", market_value: "5850.00", units: "0.50000000" };
    await show({ holdings: [US], groups: [{ ...US_GROUP, rows: [row(1, [ASHA], { gaps })] }] });
    openLines();
    expect(within(table("US stocks & ETFs")).getByText(/don't add up/).textContent).toContain("$65.00");
  });

  it.each([
    ["original", "$1,500.00", "+50.0%", /₹/, "₹1,49,856"],
    ["INR", "₹1,35,000", "+68.8%", /\$/, "₹1,49,856"],
    ["USD", "$1,500.00", "+50.0%", /₹/, "$1,665.06"],
  ] as const)("shows one currency when switched to %s", async (choice, value, pct, never, total) => {
    const { container } = await show({ view: VIEWS[choice] });
    openLines();
    const us = table("US stocks & ETFs");
    expect(us.textContent).toContain(value);
    expect(us.textContent).toContain(pct);
    expect(us.textContent).not.toMatch(never);
    expect(card("Value").textContent).toContain(total);
    // The rate and its date are said once, not on every row.
    expect(container.textContent!.split("$1 = ₹90.00")).toHaveLength(2);
    if (choice === "USD") expect(table("Mutual funds").textContent).not.toContain("₹");
  });

  it("totals one foreign currency in that currency", async () => {
    const { container } = await show({ holdings: [US], groups: [US_GROUP] });
    expect(card("Value").textContent).toContain("$1,500.00");
    expect(container.textContent).not.toContain("₹");
  });

  it("calls a fund's price NAV, and dates only a price older than the group's", async () => {
    await show();
    openLines();
    expect(within(table("US stocks & ETFs")).getByText("Price")).toBeTruthy();
    expect(within(table("Mutual funds")).getByText("NAV")).toBeTruthy();
    expect(screen.getByText("Prices of 24 Dec")).toBeTruthy();
    expect(table("US stocks & ETFs").textContent).not.toContain("24 Dec");
    expect(table("Mutual funds").textContent).toContain("22 Dec");
  });

  it("shows a deposit's terms and money, without units or average cost", async () => {
    await show();
    expect(headings("Fixed deposits")).toEqual([
      "Holding", "Share", "Principal", "Rate", "Matures", "Interest so far", "Value",
    ]);
    const [, deposit, subtotal] = within(table("Fixed deposits")).getAllByRole("row").map(
      (r) => within(r).queryAllByRole("cell").map((c) => c.textContent)
    );
    expect(deposit.slice(2)).toEqual(["₹10,000", "7.1%", "31 Jan 2030", "₹356", "₹10,356"]);
    expect(subtotal).toEqual(["Subtotal", "6.9%", "₹10,000", "", "", "₹356", "₹10,356"]);
  });

  it("shows a PMS with its owner, manager and the day its value was entered for", async () => {
    const account = holding({
      instrument_id: 7, name: "Sample PMS", kind: "custom", cost_basis: "5000000.00", market_value: "5500000.00",
      unrealized_gain: "500000.00", unrealized_gain_pct: "10.0", price_date: "2026-03-31", xirr_pct: "8.0", xirr_annualised: true,
    });
    const group = {
      ...US_GROUP, id: "pms", label: "PMS", prices_as_of: "2026-03-31",
      rows: [row(7, [part("Asha Sample", {})], { manager: "Sample Managers" })],
    };
    await show({ holdings: [account], groups: [group] });
    const line = within(table("PMS")).getByRole("row", { name: /^Sample PMS/ });
    expect(cells(line).slice(1)).toEqual(["31 Mar", "₹50,00,000", "₹55,00,000", "▲ +₹5,00,000 +10.0%", expect.stringContaining("8.0%"), expect.anything()]);
    fireEvent.click(within(line).getByRole("button", { name: /dates and notes/ }));
    expect(table("PMS").textContent).toContain("Managed by Sample Managers");
    expect(screen.getByText(/What's inside isn't known until its statement is added/)).toBeTruthy();
  });

  it("shows — for an unknown cost and leaves it out of the subtotal", async () => {
    const unknown = holding({ instrument_id: 4, name: "No Cost Ltd", market_value: "700.00", latest_price: "70" });
    const group = { ...US_GROUP, id: "india_stocks", label: "Indian stocks & ETFs", rows: [row(4, [])] };
    await show({ holdings: [unknown], groups: [group] });
    const got = cells(within(table(group.label)).getByRole("row", { name: /^No Cost/ }));
    expect(got.slice(2, 8)).toEqual(["—", expect.stringContaining("₹70"), "—", "₹700", "—", "—"]);
    expect(screen.getByText(/leave out 1 without a known cost/)).toBeTruthy();
  });

  it("keeps the missing-rate warning whichever currency is shown", async () => {
    const noRate = { ...US, market_value: null, cost_basis: null, unrealized_gain: null, fx_rate: null, fx_missing_date: "2026-12-24" };
    for (const view of [VIEWS.original, VIEWS.INR]) {
      await show({ holdings: [noRate], groups: [US_GROUP], view });
      const us = table("US stocks & ETFs");
      expect(us.textContent).toContain("No exchange rate");
      if (view.choice === "INR") expect(us.textContent).not.toMatch(/₹0|\$/);
      cleanup();
    }
  });

  it("hides every amount in privacy mode, also in the lines", async () => {
    const { container } = await show({ privacy: true });
    openLines();
    const text = container.textContent!.replaceAll("$1 = ₹90.00", "");
    expect(text).not.toMatch(/[₹$]\s?\d/);
  });

  it("opens a holding from its row or its card, and gives a phone the same figures", async () => {
    await show();
    fireEvent.click(within(table("US stocks & ETFs")).getByRole("row", { name: /^Test Corp/ }));
    expect(onSelect).toHaveBeenLastCalledWith(1);
    expect(screen.getByRole("article", { name: "Test Corp" }).textContent).toMatch(/10\.000 units at \$100\.00 Invested \$1,000\.00/);
    const card = screen.getByRole("article", { name: "Sample Bank FD" });
    expect(card.textContent).toContain("₹10,356");
    expect(card.textContent).not.toContain("7.1%");
    fireEvent.click(within(card).getByRole("button", { expanded: false }));
    expect(card.textContent).toContain("Rate7.1%");
    expect(card.textContent).not.toContain("Units");
    fireEvent.click(within(card).getByRole("button", { name: "View details for Sample Bank FD" }));
    expect(onSelect).toHaveBeenLastCalledWith(3);
  });

  it("searches and sorts, and never drops a holding the server hasn't grouped", async () => {
    const other = holding({ instrument_id: 9, name: "Another Corp", currency: "USD", market_value: "9.00", native_market_value: "0.10" });
    const groups = [{ ...US_GROUP, rows: [row(1, []), row(9, [])] }];
    await show({ holdings: [US, other, FUND], groups });
    const names = () =>
      within(table("US stocks & ETFs")).getAllByRole("row").slice(1, -1).map((r) => cells(r)[0]?.slice(0, 7));
    expect(names()).toEqual(["Test Co", "Another"]);
    fireEvent.click(within(table("US stocks & ETFs")).getByText("Holding"));
    expect(names()).toEqual(["Another", "Test Co"]);
    expect(within(table("Other assets")).getByText("Sample Flexi Cap Fund")).toBeTruthy();
    fireEvent.change(screen.getByRole("textbox", { name: "Search holdings" }), { target: { value: "flexi" } });
    expect(screen.queryByRole("table", { name: "US stocks & ETFs" })).toBeNull();
    expect(screen.getByText("1 of 3 shown")).toBeTruthy();
  });

  describe("with several types of fund", () => {
    const fund = (id: number, name: string, value: string | null, gain: string, amc: string | null = null) =>
      holding({
        instrument_id: id, name, kind: "mutual_fund", market_value: value, unrealized_gain: value && gain,
        cost_basis: value && String(Number(value) - Number(gain)), amc,
      });
    const INDEX = fund(11, "Sample Nifty Fund", "6000.00", "1000.00", "Example Mutual Fund");
    const INDEX_TWO = fund(12, "Sample Next Fund", "1500.00", "-500.00", "quant Mutual Fund");
    const GOLD = fund(13, "Sample Gold Fund", "2500.00", "500.00", "EXAMPLE MF");
    const types: FundType[] = [
      { id: "index", label: "Index", count: 2, xirr: { ...XIRR, pct: "7.7" }, totals: NO_TOTALS },
      { id: "gold_silver", label: "Gold & silver", count: 1, xirr: { ...XIRR, pct: "21.0" }, totals: NO_TOTALS },
    ];
    const fundRows = [
      row(11, [], { fund_type: "index" }), row(12, [], { fund_type: "index" }), row(13, [], { fund_type: "gold_silver" }),
    ];
    const funds = { ...GROUPS[1], rows: fundRows };
    const options = { holdings: [INDEX, INDEX_TWO, GOLD], groups: [funds], types, bucket: "funds" };
    const band = () => screen.getByRole("region", { name: "Mutual funds by type or fund house" });
    const columns = () => within(band()).getAllByRole("button").filter((b) => b.classList.contains("v2-column"));
    const column = (name: RegExp) => columns().find((b) => name.test(b.textContent!))!;
    const pressed = () => columns().filter((b) => b.getAttribute("aria-pressed") === "true").map((b) => b.textContent);
    const by = (name: string) => fireEvent.click(within(band()).getByRole("button", { name }));
    const listed = () => within(table("Mutual funds")).getAllByRole("row").slice(1, -1).map((r) => cells(r)[0]);

    it("leaves the totals to the page's header, and has a column that shows only its type and clears again", async () => {
      await show(options);
      expect(screen.queryByRole("heading", { name: "By investment type" })).toBeNull();
      expect(screen.queryByRole("group", { name: "Value" })).toBeNull();
      expect(screen.queryByRole("group", { name: "Fund type" })).toBeNull();
      expect(screen.queryByRole("region", { name: "Totals" })).toBeNull();
      for (const text of ["Invested", "Gain", "XIRR", "₹10,000"]) expect(band().textContent).not.toContain(text);
      expect(columns().map((c) => c.textContent)).toEqual(["Index 75.0% ₹7,500", "Gold & silver 25.0% ₹2,500"]);
      expect(pressed()).toEqual([]);
      fireEvent.click(column(/^Index/));
      expect(pressed()).toEqual(["Index 75.0% ₹7,500"]);
      expect(within(band()).getByRole("heading", { name: "Index" })).toBeTruthy();
      for (const text of ["Invested₹7,000", "Value₹7,500", "+₹500", "+7.7% p.a."]) expect(band().textContent).toContain(text);
      expect(screen.getByRole("heading", { name: "Mutual funds: Index (2)" })).toBeTruthy();
      expect(screen.getByText("2 of 3 shown")).toBeTruthy();
      const subtotal = cells(within(table("Mutual funds")).getByRole("row", { name: /^Subtotal/ }));
      expect(subtotal[0]).toBe("Subtotal: Index");
      expect(subtotal).toContain("₹7,500");
      expect(within(table("Mutual funds")).queryByText("Sample Gold Fund")).toBeNull();
      fireEvent.click(column(/^Index/));
      expect(pressed()).toEqual([]);
      expect(within(table("Mutual funds")).getByText("Sample Gold Fund")).toBeTruthy();
    });

    it("clears with its button too, which leaves the keyboard on the column", async () => {
      await show(options);
      expect(screen.queryByRole("button", { name: "Show all funds" })).toBeNull();
      fireEvent.click(column(/^Gold/));
      expect(listed()).toHaveLength(1);
      fireEvent.click(screen.getByRole("button", { name: "Show all funds" }));
      expect(listed()).toHaveLength(3);
      expect(document.activeElement).toBe(column(/^Gold/));
    });

    it("groups by fund house however its name is written, without an XIRR of its own, and remembers the switch", async () => {
      const unnamed = fund(14, "Sample Unnamed Fund", "500.00", "0.00", "Mutual Fund");
      const priceless = fund(15, "Sample Unpriced Fund", null, "0.00", "Other AMC Ltd");
      const held = { ...options, holdings: [...options.holdings, unnamed, priceless], groups: [{ ...funds, rows: [...fundRows, row(14, []), row(15, [])] }] };
      await show(held);
      fireEvent.click(column(/^Index/));
      by("By fund house");
      // The choice of a type doesn't carry over.
      expect(listed()).toHaveLength(5);
      // An unknown value is a dash, never 0, and still has a column to press.
      expect(columns().map((c) => c.textContent)).toEqual([
        "Example 81.0% ₹8,500", "quant 14.3% ₹1,500", "Not known 4.8% ₹500", "Other — —",
      ]);
      fireEvent.click(column(/^Example/));
      expect(listed()).toHaveLength(2);
      expect(band().textContent).not.toContain("XIRR");
      expect(screen.getByRole("heading", { name: "Mutual funds: Example (2)" })).toBeTruthy();
      fireEvent.click(column(/^Other/));
      expect(band().textContent).toMatch(/Invested—Value—Gain—/);
      fireEvent.click(column(/^Not known/));
      expect(listed()).toEqual([expect.stringContaining("Sample Unnamed Fund")]);
      cleanup();
      await show(held);
      expect(columns()).toHaveLength(4);
    });

    it("puts the small houses past the seventh in Others, each still in reach", async () => {
      const many = Array.from({ length: 9 }, (_, i) => fund(20 + i, `Sample Fund ${i}`, String(1000 - i * 100), "10.00", `House ${"ABCDEFGHI"[i]} Mutual Fund`));
      await show({ ...options, holdings: many, groups: [{ ...funds, rows: many.map((h) => row(h.instrument_id, [], { fund_type: "index" })) }], types: [types[0]] });
      // One type is nothing to choose from, so there is no switch.
      expect(within(band()).queryByRole("button", { name: "By type" })).toBeNull();
      expect(columns()).toHaveLength(8);
      expect(columns()[7].textContent).toBe("Others 9.3% ₹500");
      fireEvent.click(columns()[7]);
      expect(listed()).toEqual([expect.stringContaining("Sample Fund 7"), expect.stringContaining("Sample Fund 8")]);
      fireEvent.click(within(screen.getByRole("group", { name: "In Others" })).getByRole("button", { name: "House I" }));
      expect(listed()).toEqual([expect.stringContaining("Sample Fund 8")]);
      expect(pressed()).toEqual(["Others 9.3% ₹500"]);
      fireEvent.click(columns()[7]);
      expect(listed()).toHaveLength(9);
      expect(screen.queryByRole("group", { name: "In Others" })).toBeNull();
    });

    it("marks a chosen type for its own doubts only", async () => {
      const reasons = [{ code: "cost", label: "Cost missing", note: "Add the purchase.", count: 1, value: null, value_unknown: false, link_path: null }];
      const doubtful = { ...INDEX_TWO, quality: { state: "incomplete", label: "Cost missing", note: "", reasons } } as unknown as Holding;
      await show({ ...options, holdings: [INDEX, doubtful, GOLD] });
      fireEvent.click(column(/^Index/));
      expect(within(band()).getByRole("button", { name: "Explain Index: Cost missing" })).toBeTruthy();
      fireEvent.click(column(/^Gold/));
      expect(within(band()).queryByRole("button", { name: /^Explain/ })).toBeNull();
    });

    it("hides the amounts of its columns in privacy mode, not the shares", async () => {
      await show({ ...options, privacy: true });
      fireEvent.click(column(/^Index/));
      expect(band().textContent).not.toMatch(/[₹$]\s?\d/);
      expect(column(/^Index/).textContent).toBe("Index 75.0% ₹ •••••");
    });

    it("shows all funds of a person who has none of the chosen type, and keeps the type for the next", async () => {
      const { choosePerson } = await show(options);
      fireEvent.click(column(/^Index/));
      choosePerson("id-Ravi", [GOLD], [{ ...funds, rows: [fundRows[2]] }], [types[1]]);
      expect(await screen.findByRole("heading", { name: "Mutual funds (1)" })).toBeTruthy();
      expect(within(table("Mutual funds")).getByText("Sample Gold Fund")).toBeTruthy();
      choosePerson("id-Asha", [INDEX, GOLD], [{ ...funds, rows: [fundRows[0], fundRows[2]] }], [{ ...types[0], count: 1 }, types[1]]);
      expect(await screen.findByRole("heading", { name: "Mutual funds: Index (1)" })).toBeTruthy();
      expect(band().textContent).toContain("Value₹6,000");
    });

    it("keeps to the chosen type in dollars", async () => {
      await show({ ...options, view: VIEWS.USD });
      fireEvent.click(column(/^Index/));
      // 7,500 rupees at 90 to the dollar.
      expect(band().textContent).toContain("Value$83.33");
      const subtotal = cells(within(table("Mutual funds")).getByRole("row", { name: /^Subtotal/ }));
      expect(subtotal).toContain("$83.33");
      expect(within(table("Mutual funds")).queryByText("Sample Gold Fund")).toBeNull();
    });

    it("keeps the choice in reach when a search matches nothing of that type", async () => {
      await show(options);
      fireEvent.click(column(/^Index/));
      fireEvent.change(screen.getByRole("textbox", { name: "Search holdings" }), { target: { value: "gold" } });
      expect(screen.getByText("No Index funds match.")).toBeTruthy();
      expect(band().textContent).toContain("Value₹7,500");
      fireEvent.click(column(/^Index/));
      expect(within(table("Mutual funds")).getByText("Sample Gold Fund")).toBeTruthy();
    });

    it("keeps its row of types and one card beside the other asset types, and says where gold funds are", async () => {
      const metals = { ...US_GROUP, id: "metals", label: "Gold & silver", rows: [fundRows[2]] };
      const other = row(2, [], { fund_type: "elss" });
      await show({
        holdings: [INDEX, FUND, GOLD],
        groups: [{ ...funds, rows: [fundRows[0], other] }, metals],
        types: [types[0], { ...types[0], id: "elss", label: "ELSS (tax saver)", count: 1 }, types[1]],
      });
      const choice = within(screen.getByRole("group", { name: "Fund type" }));
      expect(choice.queryByRole("button", { name: /Gold/ })).toBeNull();
      expect(screen.getByText("1 more fund is under Gold & silver")).toBeTruthy();
      expect(document.querySelector(".v2-column")).toBeNull();
      fireEvent.click(choice.getByRole("button", { name: "Index 2" }));
      for (const text of ["₹6,000", "57.1% of mutual funds", "+₹1,000", "+7.7% p.a.", "1 holding"]) {
        expect(card("Index").textContent).toContain(text);
      }
      expect(screen.getByRole("heading", { name: "Mutual funds: Index (1)" })).toBeTruthy();
      fireEvent.click(choice.getByRole("button", { name: "All 2" }));
      expect(screen.queryByRole("group", { name: "Index" })).toBeNull();
    });

    it("has no picture when only one type and house are held", async () => {
      await show({ ...options, holdings: [INDEX], groups: [{ ...funds, rows: [fundRows[0]] }], types: [types[0]] });
      expect(screen.queryByRole("region", { name: "Mutual funds by type or fund house" })).toBeNull();
      expect(listed()).toHaveLength(1);
    });
  });
});
