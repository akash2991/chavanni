import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { CurrencyContext, type CurrencyView } from "../../lib/currency";
import { ALL_TIME, NO_DATA } from "../../testRange";
import type { Holding, Row } from "../holdingFigures";
import Allocation from "./Allocation";
import { Dividends } from "./Dividends";
import { Fees } from "./Fees";
import { MoneySent } from "./MoneySent";

const chart = vi.hoisted(() => ({ setOption: vi.fn(), on: vi.fn(), resize: vi.fn(), dispose: vi.fn() }));
vi.mock("../../../charts/echartsLoader", () => ({ loadECharts: async () => ({ init: () => chart }) }));

const dated = { range: ALL_TIME, partial_fy: null, current_fy: "2026-27" };
const sent = (more: object = {}) => ({
  count: 2, withdrawn: "18090.00", received: "18000.00", received_unknown: 0, dollars: "200.00", dollars_unknown: 0, rate: "90.4500", rate_before_gst: "90.0000",
  gst: "90.00", gst_unknown: 0, tcs: "0.00", tcs_unknown: 0, bank_fee: null, bank_fee_unknown: 2, ...more,
});
const NONE = sent({ count: 0, withdrawn: "0.00", received: null, dollars: null, rate: null, rate_before_gst: null, gst: null, tcs: null, bank_fee_unknown: 0 });
const ONE = sent({ count: 1, withdrawn: "9045.00", received: "9000.00", dollars: "100.00", gst: "45.00" });
const ASHA = { pan_id: "p1", label: "Asha" };
const transfer = (more: object = {}) => ({
  ...ASHA, direction: "in", day: "2026-05-06", fy: "2026-27", bank: "HDFC", broker: "Sample US Broker", withdrawn: "9045.00",
  tcs: "0.00", gst: "45.00", received: "9000.00", dollars: "100.00", rate: "90.4500", kind: "sip", estimated: true, bank_txn_id: 5, bank_note: null, ...more,
});
const TRANSFERS = {
  ...dated,
  sent: {
    total: sent(),
    people: [{ ...ASHA, sums: sent() }],
    years: [
      { fy: "2026-27", total: sent(), people: [{ ...ASHA, sums: sent() }] },
      { fy: "2025-26", total: NONE, people: [] },
    ],
  },
  returned: {
    total: sent({ count: 1, withdrawn: "4600.00", received: null, dollars: "50.00", rate: "92.0000", rate_before_gst: null }),
    people: [{ ...ASHA, sums: sent({ count: 1 }) }],
    years: [{ fy: "2026-27", total: sent({ count: 1 }), people: [{ ...ASHA, sums: sent({ count: 1 }) }] }],
  },
  kinds: (["sip", "lump_sum"] as const).map((kind) => ({ kind, total: ONE, people: [{ ...ASHA, sums: ONE }] })),
  parts: (["sip", "lump_sum"] as const).map((kind) => ({ ...ASHA, fy: "2026-27", kind, sums: ONE })),
  transfers: [transfer(), transfer({ day: "2026-04-06", gst: null, received: null, kind: "lump_sum", estimated: false, bank_txn_id: null, bank_note: "No statement covers it." })],
  errors: [],
};
const usd = (native: string) => ({ native, inr: String(Number(native) * 90) });
const paid = (more: object = {}) => ({
  count: 2, gross: usd("60.00"), tax: usd("15.00"), net: usd("45.00"), tax_unknown: 0, tax_unknown_gross: usd("0.00"),
  reinvested: 0, ...more,
});
const DIVIDENDS = {
  ...dated,
  currency: "USD",
  total: paid(),
  months_counted: 9,
  average_month: { gross: usd("6.67"), tax: usd("1.67"), net: usd("5.00") },
  average_year: null,
  months: [{ month: "2026-04", sums: paid() }],
  years: [{ fy: "2026-27", sums: paid() }],
  people: [{ ...ASHA, sums: paid() }],
  stocks: [
    { instrument_id: 7, name: "Sample US Co", share_pct: "75.0000", sums: paid(), people: [{ ...ASHA, sums: paid() }, { pan_id: "p2", label: "Ravi", sums: paid() }] },
    { instrument_id: 8, name: "Other US Inc", share_pct: "25.0000", sums: paid(), people: [{ ...ASHA, sums: paid() }] },
  ],
  payments: [{ ...ASHA, event_id: 1, day: "2026-04-01", fy: "2026-27", instrument_id: 7, name: "Sample US Co", gross: usd("60.00"), tax: null, net: null, reinvested: false }],
  without_amount: 0,
};
const side = (more: object = {}) => ({
  trades: 3, traded: usd("500.00"), amount_unknown: 0, fees: usd("2.00"), fees_unknown: 0, pct: "0.40", ...more,
});
const sides = (more: object = {}) => ({ buys: side(more), sales: side({ trades: 0, fees: null, pct: null }), total: side(more) });
const FEES = {
  ...dated, currency: "USD", total: sides(), people: [{ ...ASHA, sums: sides() }],
  years: [{ fy: "2026-27", total: sides(), people: [{ ...ASHA, sums: sides() }] }], broker_charges: [], broker_total: null,
};
const NO_FEES = sides({ traded: { inr: "5000.00", native: null }, fees: null, fees_unknown: 3, pct: null });
const INDIAN_FEES = {
  ...FEES, currency: null, total: NO_FEES, people: [{ ...ASHA, sums: NO_FEES }],
  years: [{ fy: "2026-27", total: NO_FEES, people: [{ ...ASHA, sums: NO_FEES }] }],
  broker_charges: [{
    ...ASHA, broker: "Zerodha", period_from: "2024-04-01", period_to: "2026-12-20", trade_charges: "123.45", other_charges: "300.00",
  }],
  broker_total: { period_from: "2024-04-01", period_to: "2026-12-20", trade_charges: "123.45", other_charges: "300.00" },
};
const PAYMENT = {
  day: "2026-05-06", account: "Asha, HDFC Bank ••4321", amount: "9000.00", narration: "SAMPLE FOREX DEAL",
  source: { file_name: "made-up.xlsx", file_id: null, row: 4 },
};

const media = (matches: boolean) => () => ({ matches, addEventListener: vi.fn(), removeEventListener: vi.fn() });
const answers: Record<string, object> = {};
beforeEach(() => {
  localStorage.clear();
  vi.stubGlobal("ResizeObserver", class { observe() {} disconnect() {} });
  vi.stubGlobal("matchMedia", media(false));
  Object.assign(answers, {
    "us-wallet": { wallets: [], errors: [] }, "us-transfers": TRANSFERS, "stock-dividends": DIVIDENDS, "trading-fees": FEES, "bank/transactions": PAYMENT,
  });
  vi.stubGlobal("fetch", vi.fn((url: RequestInfo | URL) => {
    const key = Object.keys(answers).find((k) => String(url).includes(k))!;
    return Promise.resolve(new Response(JSON.stringify(answers[key])));
  }));
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  vi.unstubAllGlobals();
});

const PAGE = { panId: "", refreshToken: 1, privacy: false };
/** The chart as last drawn. */
const drawn = () => chart.setOption.mock.calls.at(-1)![0];
const bars = () => (drawn().series as { name?: string; data: unknown[] }[]).slice(0, -1).map((s) => [s.name, ...s.data]);
const text = (el: HTMLElement) => el.textContent;
const press = (name: string | RegExp) => fireEvent.click(screen.getByRole("button", { name }));

describe("Money sent", () => {
  it("has one rate for each year, and money sent back apart from it", async () => {
    render(<MoneySent {...PAGE} />);
    expect(text((await screen.findByText("Withdrawn from bank")).closest("dl")!)).toMatch(/₹18,090.*Reached Sample US Broker\$200\.00₹18,000 after TCS and GST.*₹90\.45$/);
    const rows = within(screen.getByRole("table", { name: "Money sent" })).getAllByRole("row");
    // A year in which nothing was sent is a gap in the chart, and no row.
    expect(rows.map(text)).toEqual(["YearWithdrawnTCSGSTReceivedDollarsRate", "FY 2026-27 so far₹18,090₹0₹90₹18,000$200.00₹90.45"]);
    expect(text(screen.getByRole("table", { name: "Sent back to the bank" }))).toContain("1 withdrawal");
    await vi.waitFor(() => expect(bars()).toEqual([["Asha", "-", 18090]]));
  });

  it("is grouped by person in the chart and the table alike, and remembers it", async () => {
    render(<MoneySent {...PAGE} />);
    await screen.findByText("Withdrawn from bank");
    press("Person");
    await vi.waitFor(() => expect(bars()).toEqual([["2025-26", "-"], ["2026-27", 18090]]));
    expect(drawn().xAxis.data).toEqual(["Asha"]);
    expect(screen.getByRole("columnheader", { name: "Person" })).toBeTruthy();
    cleanup();
    render(<MoneySent {...PAGE} />);
    expect(await screen.findByRole("columnheader", { name: "Person" })).toBeTruthy();
  });

  it("is grouped into SIPs and lump sums, and says once that SIPs are estimated", async () => {
    render(<MoneySent {...PAGE} />);
    await screen.findByText("Withdrawn from bank");
    press("Type");
    await vi.waitFor(() => expect(bars()).toEqual([["Asha", 9045, 9045]]));
    expect(drawn().xAxis.data).toEqual(["SIP", "Lump sum"]);
    expect(screen.getAllByText(/estimated/)).toHaveLength(1);
    press("SIP");
    expect(screen.getByRole("button", { name: /^Asha · FY 2026-27 so far ?· 1 transfer$/ })).toBeTruthy();
  });

  it("opens a year to its SIPs and lump sums, then to each transfer and its bank payment", async () => {
    render(<MoneySent {...PAGE} />);
    fireEvent.click(await screen.findByRole("button", { name: /^FY 2026-27/ }));
    press(/^Asha · Lump sum/);
    expect(screen.getByText("Rate before GST").nextSibling?.textContent).toBe("₹90.00");
    expect(screen.getByText(/No statement covers it\./)).toBeTruthy();
    press(/^Asha · SIP/);
    press(/^Bank payment: 6 May/);
    expect(await screen.findByText("SAMPLE FOREX DEAL")).toBeTruthy();
  });

  it("hides every amount in privacy mode, also the bank's text and in the chart", async () => {
    render(<MoneySent {...PAGE} privacy />);
    fireEvent.click(await screen.findByRole("button", { name: /^FY 2026-27/ }));
    press(/^Asha · SIP/);
    press(/^Bank payment/);
    await screen.findByText("Hidden in privacy mode");
    expect(document.body.textContent).not.toMatch(/[₹$]\s?\d|90\.45|18,090|SAMPLE FOREX|4321/);
    await vi.waitFor(() => expect(chart.setOption).toHaveBeenCalled());
    expect(drawn().tooltip.formatter([{ dataIndex: 1 }]).textContent).not.toMatch(/[₹$]\d|90/);
    expect(drawn().yAxis.axisLabel.formatter(18090)).not.toMatch(/\d/);
  });

  it("shows nothing for a person with none of it", async () => {
    answers["us-transfers"] = { ...TRANSFERS, range: NO_DATA, transfers: [] };
    render(<MoneySent {...PAGE} />);
    await vi.waitFor(() => expect(screen.queryByRole("status")).toBeNull());
    expect(screen.queryByText("Withdrawn from bank")).toBeNull();
  });
});

describe("Dividends", () => {
  it("starts with the average a month, and explains it behind the question mark", async () => {
    render(<Dividends {...PAGE} bucket="us_stocks" />);
    expect(text((await screen.findByText("Average a month")).closest("dl")!)).toContain("$6.67");
    press("About Dividends");
    expect((await screen.findAllByText(/divided by 9 calendar months/)).length).toBeGreaterThan(0);
  });

  it("adds a stock up across people, as a pie or bars, and opens it to people and payments", async () => {
    render(<Dividends {...PAGE} bucket="us_stocks" />);
    await screen.findByText("Average a month");
    expect(screen.queryByRole("button", { name: "Bars" })).toBeNull();
    press("Stock");
    await vi.waitFor(() => expect(drawn().series[0].type).toBe("pie"));
    expect(drawn().series[0].data.map((p: { name: string; value: number }) => [p.name, p.value])).toEqual([["Sample US Co", 75], ["Other US", 25]]);
    press("Bars");
    await vi.waitFor(() => expect(drawn().series[0].type).toBe("bar"));
    press("Sample US Co");
    expect(within(screen.getByRole("table", { name: "By person" })).getAllByRole("row")).toHaveLength(3);
    expect(text(screen.getByRole("table", { name: "Payments" }))).toMatch(/1 Apr.*Asha.*\$60\.00——$/);
  });

  it("asks for one person's figures, and has no grouping by person then", async () => {
    render(<Dividends {...PAGE} panId="p1" bucket="us_stocks" />);
    await screen.findByText("Average a month");
    expect(screen.queryByRole("button", { name: "Person" })).toBeNull();
    expect(vi.mocked(fetch).mock.calls.every(([url]) => String(url).includes("pan_id=p1"))).toBe(true);
  });
});

describe("Fees", () => {
  it("shows them as a part of what was traded", async () => {
    render(<Fees {...PAGE} bucket="us_stocks" />);
    expect(text((await screen.findByText("Fees paid")).closest("dl")!)).toMatch(/\$2\.00.*0\.40%$/);
  });

  it("never shows ₹0 for Indian fees that no file has, only the broker's own totals", async () => {
    answers["trading-fees"] = INDIAN_FEES;
    const { container } = render(<Fees {...PAGE} bucket="india_stocks" />);
    const top = (await screen.findByText("Zerodha: charges on trades")).closest("dl")!;
    expect(text(top)).toMatch(/₹123\.45.*1 Apr 2024 to 20 Dec.*₹300\.00/);
    expect(container.textContent).not.toMatch(/₹0(?!\d)/);
  });
});

const stock = (id: number, pct: string, over: Partial<Holding> = {}): Row => ({
  holding: { instrument_id: id, name: `Sample ${id} Ltd`, ticker: `SMP${id}`, currency: "INR", market_value: `${Number(pct) * 10000}`, ...over } as unknown as Holding,
  hasUnits: true, deposit: null, people: [], gaps: {}, sharePct: pct,
});
const onSelect = vi.fn();
const allocation = async (rows: Row[], { choice = "original" as CurrencyView["choice"], privacy = false } = {}) => {
  const totals = { netWorth: "1000000", gain: "0", gainPct: null, invested: "0" } as unknown as React.ComponentProps<typeof Allocation>["totals"];
  render(
    <CurrencyContext.Provider value={{ choice, usdRate: { rate: 90, date: "2026-12-24", source: "SBI" } }}>
      <Allocation of="India stocks" count={rows.length} rows={rows} colours={[]} totals={totals} xirr={null} summary={null} rate={null} privacy={privacy} onSelect={onSelect} />
    </CurrencyContext.Provider>
  );
  await act(async () => {});
};
const tipOf = (at: number) => drawn().tooltip.formatter({ dataIndex: at }).textContent;

describe("Allocation", () => {
  it("is one chart, a pie first, and remembers bars", async () => {
    await allocation([stock(3, "80.00"), stock(1, "20.00")]);
    expect(screen.getAllByRole("img")).toHaveLength(1);
    expect(drawn().series[0].type).toBe("pie");
    expect(drawn().series[0].label.formatter({ dataIndex: 1 })).toBe("Sample 1  20.0%");
    press("Bars");
    expect(drawn().series[0].data.map((b: { value: number }) => b.value)).toEqual([80, 20]);
    cleanup();
    await allocation([stock(3, "80.00"), stock(1, "20.00")]);
    expect(drawn().series[0].type).toBe("bar");
  });

  it("follows the dollar view, keeps a US stock's own dollars, and hides amounts", async () => {
    const us = [stock(1, "60.00", { currency: "USD", native_market_value: "6500.50" }), stock(2, "40.00")];
    await allocation(us);
    expect(tipOf(0)).toMatch(/60\.00% · \$6,?\.?5/);
    cleanup();
    await allocation(us, { choice: "USD" });
    expect(tipOf(1)).toContain("$4");
    cleanup();
    await allocation(us, { privacy: true });
    expect(tipOf(0)).not.toMatch(/[₹$]\s?\d/);
  });

  it("puts the smallest into one part past 25, which opens nothing", async () => {
    await allocation(Array.from({ length: 30 }, (_, i) => stock(i + 1, i < 20 ? "4.50" : "1.00")));
    const parts = drawn().series[0].data;
    expect(parts).toHaveLength(25);
    expect(parts[24].value).toBeCloseTo(6);
    chart.on.mock.calls[0][1]({ dataIndex: 24 });
    expect(onSelect).not.toHaveBeenCalled();
  });

  it("opens a stock on a click, and on a touch screen on the second tap", async () => {
    await allocation([stock(7, "70.00"), stock(8, "30.00")]);
    const click = chart.on.mock.calls[0][1] as (e: { dataIndex: number }) => void;
    click({ dataIndex: 1 });
    expect(onSelect).toHaveBeenLastCalledWith(8);
    vi.stubGlobal("matchMedia", media(true));
    click({ dataIndex: 0 });
    expect(onSelect).toHaveBeenCalledTimes(1);
    click({ dataIndex: 0 });
    expect(onSelect).toHaveBeenLastCalledWith(7);
  });
});
