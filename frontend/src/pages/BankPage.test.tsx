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
}
const show = (privacy = false) =>
  render(
    <BankPage
      privacy={privacy}
      themeKey="t"
      initialOwner=""
      startOnImport={false}
      onOpenReconcile={() => undefined}
    />
  );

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
