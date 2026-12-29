import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ALL_TIME, NO_DATA } from "../../testRange";
import StockMoneyPanels from "./StockMoneyPanels";

vi.mock("../../../charts/LedgerChart", () => ({
  LedgerChart: ({ title, tableRows }: { title: string; tableRows: string[][] }) => (
    <figure aria-label={title}>{tableRows.map((r) => r.join(" | ")).join("; ")}</figure>
  ),
}));

const dated = { range: ALL_TIME, partial_fy: null, current_fy: "2026-27" };
const sent = (more: object = {}) => ({
  count: 2, rupees: "18090.00", dollars: "200.00", dollars_unknown: 0, rate: "90.4500", rate_before_gst: "90.0000",
  gst: "90.00", gst_unknown: 0, tcs: null, tcs_unknown: 2, bank_fee: null, bank_fee_unknown: 2, ...more,
});
const NONE = sent({ count: 0, rupees: "0.00", dollars: null, rate: null, rate_before_gst: null, gst: null, tcs_unknown: 0, bank_fee_unknown: 0 });
const ASHA = { pan_id: "p1", label: "Asha" };
const transfer = (more: object = {}) => ({
  ...ASHA, direction: "in", day: "2026-05-06", fy: "2026-27", bank: "HDFC", broker: "Sample US Broker", rupees: "9045.00",
  gst: "45.00", dollars: "100.00", rate: "90.4500", how: "sip", bank_txn_id: 5, bank_note: null, ...more,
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
    total: sent({ count: 1, rupees: "4600.00", dollars: "50.00", rate: "92.0000", rate_before_gst: null }),
    people: [{ ...ASHA, sums: sent({ count: 1 }) }],
    years: [{ fy: "2026-27", total: sent({ count: 1 }), people: [{ ...ASHA, sums: sent({ count: 1 }) }] }],
  },
  transfers: [transfer(), transfer({ day: "2026-04-06", gst: null, how: "lump_sum", bank_txn_id: null, bank_note: "No statement covers it." })],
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
  people: [
    {
      ...ASHA, sums: paid(), average_month: { gross: usd("6.67"), tax: null, net: null },
      stocks: [{
        instrument_id: 7, name: "Sample US Co", sums: paid(),
        payments: [{ event_id: 1, day: "2026-04-01", gross: usd("60.00"), tax: null, net: null, reinvested: false }],
      }],
    },
  ],
  without_amount: 0,
};
const side = (more: object = {}) => ({
  trades: 3, traded: usd("500.00"), amount_unknown: 0, fees: usd("2.00"), fees_unknown: 0, pct: "0.40", ...more,
});
const sides = (more: object = {}) => ({ buys: side(more), sales: side({ trades: 0, fees: null, pct: null }), total: side(more) });
const FEES = {
  ...dated, currency: "USD", total: sides(), people: [{ ...ASHA, sums: sides() }],
  years: [{ fy: "2026-27", total: sides(), people: [{ ...ASHA, sums: sides() }] }], broker_charges: [],
};
const NO_FEES = sides({ traded: { inr: "5000.00", native: null }, fees: null, fees_unknown: 3, pct: null });
const INDIAN_FEES = {
  ...FEES, currency: null, total: NO_FEES, people: [{ ...ASHA, sums: NO_FEES }],
  years: [{ fy: "2026-27", total: NO_FEES, people: [{ ...ASHA, sums: NO_FEES }] }],
  broker_charges: [{
    ...ASHA, broker: "Zerodha", period_from: "2024-04-01", period_to: "2026-12-20", trade_charges: "123.45", other_charges: "300.00",
  }],
};
const PAYMENT = {
  day: "2026-05-06", account: "Asha, HDFC Bank ••4321", amount: "9000.00", narration: "SAMPLE FOREX DEAL",
  source: { file_name: "made-up.xlsx", file_id: null, row: 4 },
};

const answers: Record<string, object> = {};
beforeEach(() => {
  localStorage.clear();
  Object.assign(answers, {
    "us-transfers": TRANSFERS, "stock-dividends": DIVIDENDS, "trading-fees": FEES, "bank/transactions": PAYMENT,
  });
  vi.stubGlobal("fetch", vi.fn((url: RequestInfo | URL) => {
    const key = Object.keys(answers).find((k) => String(url).includes(k))!;
    return Promise.resolve(new Response(JSON.stringify(answers[key])));
  }));
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const show = (props: { panId?: string; bucket?: "us_stocks" | "india_stocks"; privacy?: boolean } = {}) =>
  render(<StockMoneyPanels panId="" bucket="us_stocks" refreshToken={1} privacy={false} {...props} />);
const panel = (name: string) => screen.findByRole("region", { name });
const SENT = "Money sent to the US account";

describe("StockMoneyPanels", () => {
  it("shows the average rate, and money sent back apart from it", async () => {
    show();
    const box = within(await panel(SENT));
    const totals = await box.findByLabelText(`${SENT}, totals`);
    expect(totals.textContent).toMatch(/2 transfers.*\$200\.00.*₹90\.45₹90\.00 before GST/);
    expect(box.getByRole("figure").textContent).toBe("FY 2025-26 | — | —; FY 2026-27 | 18,090 | 90.45");
    expect(box.getByRole("table", { name: "Money sent back to the bank" }).textContent).toContain("1 withdrawal");
    expect(box.getByText(/^TCS: —/)).toBeTruthy();
  });

  it("opens a person's year to each transfer and its bank payment", async () => {
    show();
    const box = within(await panel(SENT));
    const table = within(await box.findByRole("table", { name: SENT }));
    fireEvent.click(table.getByRole("button", { name: /^Asha, .*2026-27/ }));
    expect(table.getByText("GST not known")).toBeTruthy();
    expect(table.getByText("No statement covers it.")).toBeTruthy();
    fireEvent.click(table.getByRole("button", { name: /^Bank payment: 6 May/ }));
    expect(await table.findByText("SAMPLE FOREX DEAL")).toBeTruthy();
  });

  it("says what a dividend average divides by, and why there is no yearly one yet", async () => {
    show();
    const box = within(await panel("Dividends"));
    expect((await box.findByLabelText(/averages and totals/)).textContent).toMatch(/\$6\.67.*Average a year—Needs 12 months/);
    expect(box.getByText(/divide the total by 9 calendar months/)).toBeTruthy();
    fireEvent.click(box.getByRole("button", { name: "Asha: show each share" }));
    fireEvent.click(box.getByRole("button", { name: /^Sample US Co, Asha/ }));
    expect(box.getByRole("row", { name: /^1 Apr/ }).textContent).toMatch(/\$60\.00.*——$/);
  });

  it("asks for one person's figures, and lists their shares without a level for the person", async () => {
    show({ panId: "p1" });
    const box = within(await panel("Dividends"));
    expect(await box.findByRole("button", { name: /^Sample US Co/ })).toBeTruthy();
    const asked = vi.mocked(fetch).mock.calls.map(([url]) => String(url));
    expect(asked.every((url) => url.includes("pan_id=p1"))).toBe(true);
  });

  it("shows fees as a part of what was traded", async () => {
    show();
    const box = within(await panel("Fees on buying and selling"));
    expect((await box.findByLabelText(/, totals$/)).textContent).toMatch(/\$2\.00.*0\.40%/);
  });

  it("never shows ₹0 for Indian fees that no file has, only the broker's own total", async () => {
    answers["trading-fees"] = INDIAN_FEES;
    show({ bucket: "india_stocks" });
    const box = await panel("Fees on buying and selling");
    expect((await within(box).findByLabelText("Zerodha charges, Asha")).textContent).toMatch(
      /₹123\.45All trades, 1 Apr 2024 to 20 Dec.*₹300\.00/
    );
    expect(box.textContent).toMatch(/The fees on 3 trades aren't known/);
    expect(box.textContent).not.toMatch(/₹0(?!\d)/);
    expect(within(box).queryByRole("figure")).toBeNull();
    expect(screen.queryByRole("region", { name: SENT })).toBeNull();
  });

  it("hides every amount in privacy mode, also the bank's text and in the charts' tables", async () => {
    show({ privacy: true });
    const box = within(await panel(SENT));
    const table = within(await box.findByRole("table", { name: SENT }));
    fireEvent.click(table.getByRole("button", { name: /^Asha, .*2026-27/ }));
    fireEvent.click(table.getByRole("button", { name: /^Bank payment/ }));
    await box.findByText("Hidden in privacy mode");
    await within(await panel("Dividends")).findByRole("figure");
    await within(await panel("Fees on buying and selling")).findByRole("figure");
    expect(document.body.textContent).not.toMatch(/[₹$]\s?\d|90\.45|18,090|SAMPLE FOREX|4321/);
  });

  it("shows nothing for a person with none of it", async () => {
    const none = { range: NO_DATA };
    answers["us-transfers"] = { ...TRANSFERS, ...none, transfers: [] };
    answers["stock-dividends"] = { ...DIVIDENDS, ...none };
    answers["trading-fees"] = { ...FEES, ...none };
    show();
    await vi.waitFor(() => expect(screen.queryAllByRole("region")).toEqual([]));
  });
});
