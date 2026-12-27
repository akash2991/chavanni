import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { BankPage } from "./BankPage";

vi.mock("../charts/LedgerChart", () => ({ LedgerChart: () => <div>chart</div> }));

const overview = (more: object = {}) => ({
  owners: [
    { id: "p1", label: "Asha", kind: "person", has_account: true },
    { id: "p2", label: "Ravi", kind: "person", has_account: false },
  ],
  accounts: [{ id: 1, bank: "HDFC Bank", last4: "1111", owner_id: "p1", owner_label: "Asha" }],
  years: ["2025-26"],
  categories: [
    { key: "transport", label: "Transport", direction: "out" },
    { key: "salary", label: "Salary", direction: "in" },
    { key: "needs_review", label: "Needs review", direction: "both" },
  ],
  small_amount_limit: "1000.00",
  totals: {
    money_in: "90000.00", money_out: "4500.00", net: "85500.00", family_in: "0.00",
    family_out: "2000.00", family_net: "-2000.00", unseen_in: "0.00", unseen_out: "2000.00",
    reversed_in: "0.00", reversed_out: "0.00", balance_change: "83500.00", count: 4,
  },
  months: [{ month: "2025-04", money_in: "90000.00", money_out: "4500.00" }],
  by_category: [
    { category: "salary", direction: "in", amount: "90000.00", count: 1 },
    { category: "needs_review", direction: "out", amount: "4500.00", count: 1 },
  ],
  loops: [
    {
      account_id: 1, start: "2025-04-01", end: "2026-03-31", opening: "10.00",
      money_in: "90000.00", money_out: "6500.00", closing: "83510.00", closes: true,
    },
  ],
  friends: [],
  ...more,
});
const TRANSACTIONS = {
  rows: [
    {
      id: 5, day: "2025-04-03", account_id: 1, owner_label: "Asha", payee: "KIRAN RAO",
      narration: "UPI-KIRAN RAO-••0001", direction: "out", amount: "4500.00", balance: "10.00",
      category: "needs_review", source: "auto", reason: "Not recognised", has_payee: true,
      payee_count: 3,
    },
  ],
  total: 1, amount_in: "0.00", amount_out: "4500.00",
};
function serve(first: object = overview(), replies: Record<string, object> = {}) {
  const mock = vi.fn((url: RequestInfo | URL) => {
    const path = String(url);
    const found = Object.entries(replies).find(([part]) => path.includes(part))?.[1];
    const body =
      found ??
      (path.includes("/overview") ? first : TRANSACTIONS);
    return Promise.resolve(new Response(JSON.stringify(body)));
  });
  vi.stubGlobal("fetch", mock);
  return mock;
}
const FOUND = {
  results: [
    {
      how: "exact", day: "2025-05-06", direction: "out", amount: "5000.00", owner_label: "Asha",
      account: "HDFC Bank ••1111", payee: "FUND HOUSE", method: "NEFT",
      narration: "NEFT-FUND HOUSE-500000000042", reference: "500000000042", explained: true,
      title: "Paid for this investment", detail: "You linked them.",
      paid_for: [
        { name: "Sample Flexi Cap Fund", day: "2025-05-06", amount: "5000.00", units: "10", usd: null, instrument_id: 4 },
      ],
      todo: [],
      source: { file_name: "bank.xlsx", period_from: "2025-04-01", period_to: "2026-03-31", row: 7 },
      transaction: TRANSACTIONS.rows[0],
    },
    {
      how: "exact", day: "2025-05-07", direction: "out", amount: "700.00", owner_label: "Ravi",
      account: "Mutual funds", payee: "Sample Debt Fund", method: null, narration: null, reference: null,
      explained: false, title: "No bank payment is matched with this record", detail: "",
      paid_for: [], todo: [{ action: "statement", text: "Missing: Ravi's bank statement." }],
      source: null, transaction: null,
    },
  ],
  total: 2, elsewhere: 0,
};
const find = async (text: string) =>
  fireEvent.change(await screen.findByLabelText("Find a transaction", { selector: "input" }), { target: { value: text } });

const page = (privacy = false, more: object = {}) => (
    <BankPage
      privacy={privacy}
      themeKey="t"
      owner=""
      startOnImport={false}
      onImported={() => undefined}
      onOpenReconcile={() => undefined}
      onOpenHolding={() => undefined}
      {...more}
    />
);
const show = (privacy = false, more: object = {}) => render(page(privacy, more));

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("BankPage", () => {
  it("shows totals with family transfers apart, and the account closing", async () => {
    serve();
    show();
    expect(await screen.findByText("Where money went")).toBeTruthy();
    expect(screen.getAllByText("₹85,500").length).toBe(1);
    expect(screen.getByText("−₹2,000")).toBeTruthy();
    expect(screen.getByText("Balances")).toBeTruthy();
  });

  it("hides every amount in privacy mode", async () => {
    serve();
    const { container } = show(true);
    await screen.findByText("Where money went");
    expect(container.textContent).not.toMatch(/₹\d/);
  });

  it("opens on Import when there are no statements", async () => {
    serve(overview({ accounts: [], years: [], loops: [], months: [], by_category: [] }));
    show();
    expect(await screen.findByText("No bank statements yet")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Choose files" })).toBeTruthy();
  });

  it("follows the person chosen in the header, and has no list of people itself", async () => {
    const mock = serve();
    const { rerender } = show();
    await screen.findByText("Where money went");
    expect(screen.queryByText(/Whole family/)).toBeNull();
    expect(screen.queryByLabelText("Person")).toBeNull();
    rerender(page(false, { owner: "huf:sample" }));
    await screen.findByText("Where money went");
    const urls = mock.mock.calls.map(([u]) => String(u));
    expect(urls.at(-1)).toContain("owner=huf%3Asample");
  });

  it("says when the server fails, with a way to try again", async () => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(new Response("{}", { status: 500 }))));
    show();
    expect(await screen.findByText("Bank transactions couldn't be loaded")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Try again" })).toBeTruthy();
  });

  it("offers to change every payment to the same payee", async () => {
    serve();
    show();
    fireEvent.click(await screen.findByRole("tab", { name: /Needs review/ }));
    fireEvent.click(await screen.findByRole("button", { name: /Change category of KIRAN RAO/ }));
    const dialog = await screen.findByRole("dialog");
    const all = within(dialog).getByRole("button", { name: "Apply to all 3 to this payee" });
    expect((all as HTMLButtonElement).disabled).toBe(true);
  });

  it("finds a payment, says why and where from, and keeps the text out of the URL", async () => {
    const mock = serve(overview(), { "/api/bank/find": FOUND });
    const onOpenHolding = vi.fn();
    show(false, { onOpenHolding });
    await find("500000000042");
    expect(await screen.findByText("Paid for this investment")).toBeTruthy();
    expect(screen.getByText(/bank\.xlsx, row 7/)).toBeTruthy();
    expect(screen.getByText("Missing: Ravi's bank statement.")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /Open holding/ }));
    expect(onOpenHolding).toHaveBeenCalledWith(4);
    expect(mock.mock.calls.some(([u]) => String(u).includes("500000000042"))).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: /Add a statement/ }));
    expect(screen.queryByText("Paid for this investment")).toBeNull();
    expect(screen.getByRole("button", { name: "Choose files" })).toBeTruthy();
  });

  it("hides the bank's text, reference and amounts of a result in privacy mode", async () => {
    serve(overview(), { "/api/bank/find": FOUND });
    const { container } = show(true);
    await find("fund house");
    await screen.findByText("Paid for this investment");
    expect(container.textContent).not.toContain("500000000042");
    expect(container.textContent).not.toMatch(/₹\d/);
    expect(screen.getAllByText("Hidden in privacy mode").length).toBe(2);
  });

  it("says who was searched and offers everyone when nothing is found", async () => {
    const mock = serve(overview(), { "/api/bank/find": { results: [], total: 0, elsewhere: 3 } });
    show(false, { owner: "p1", findText: "sample 700" });
    expect(await screen.findByText(/Nothing found, for Asha only/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Search everyone (3 more)" }));
    expect(await screen.findByText(/among everyone/)).toBeTruthy();
    const bodies = mock.mock.calls.filter(([u]) => String(u).includes("/find")).length;
    expect(bodies).toBe(2);
  });

  it("asks whose broker account a funds statement is before saving", async () => {
    const file = {
      file_name: "funds.xlsx", token: "t1", kind: "broker", bank: "Zerodha", last4: null,
      owner_label: null, period_from: "2025-04-01", period_to: "2026-03-31", opening: "0.00",
      money_in: "5000.00", money_out: "0.00", closing: "5000.00", row_count: 1, new_count: 1,
      already_saved: 0, needs_owner: true, notes: [], problems: [],
    };
    const bad = { ...file, file_name: "bad.xlsx", token: null, needs_owner: false, problems: ["Row 7: no."] };
    serve(overview(), { "/import/preview": { files: [file, bad] } });
    show();
    fireEvent.click(await screen.findByRole("tab", { name: "Import" }));
    fireEvent.change(await screen.findByLabelText("Bank statement files"), {
      target: { files: [new File(["x"], "funds.xlsx")] },
    });
    expect(await screen.findByText("Row 7: no.")).toBeTruthy();
    const save = screen.getByRole("button", { name: "Save 1 file" }) as HTMLButtonElement;
    expect(save.disabled).toBe(true);
  });
});
