import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { RecurringPage } from "./RecurringPage";

vi.mock("../../charts/LedgerChart", () => ({
  LedgerChart: ({ title, tableRows }: { title: string; tableRows: string[][] }) => (
    <section aria-label={title}>{tableRows.map((r) => r.join(" ")).join("; ")}</section>
  ),
}));

const item = (more: object = {}) => ({
  id: 7, name: "Sample Landlord", group: "rent", kind: "", every: "monthly", latest: "30000.00", average: null,
  several_a_month: false, monthly_cost: "30000.00", yearly_cost: "360000.00", first_paid: "2026-01-02",
  last_paid: "2026-12-02", next_expected: "2027-01-02", standing: "on_time", statements_end: null, owner_id: "p1",
  owner_label: "Asha", last_owner_label: "Asha", confirmed: false, why: "", card_since: false, payment_count: 1,
  payments: [{ txn_id: 7, day: "2026-12-02", amount: "30000.00", account: "HDFC Bank ••1111", owner_label: "Asha" }],
  ...more,
});
const cost = { monthly: "30000.00", yearly: "360000.00", count: 1 };
const report = (more: object = {}) => ({
  has_statements: true, total: cost, committed: cost, regular: { monthly: "0.00", yearly: "0.00", count: 0 },
  groups: [{ ...cost, group: "rent", committed: true }],
  people: [{ ...cost, owner_id: "p1", owner_label: "Asha" }],
  months: [{ month: "2026-12", total: "30000.00", by_group: { rent: "30000.00" }, dues: [] }],
  card: { monthly: "20000.00", months: 12 }, behind: [], items: [item()], maybe: [], stopped: [], dismissed: [],
  ...more,
});

const sent: { url: string; body: unknown }[] = [];
function serve(body: object) {
  sent.length = 0;
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    if (init?.method === "POST") {
      sent.push({ url, body: JSON.parse(String(init.body)) });
      return Response.json({ changed: 1, undo: "t" });
    }
    return Response.json(body);
  }));
}
const show = (privacy = false) => render(<RecurringPage privacy={privacy} themeKey="k" owner="" />);

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("RecurringPage", () => {
  it("shows the minimum, what must be paid, and card bills beside it", async () => {
    serve(report());
    show();
    expect(await screen.findByText("Card bills, average")).toBeTruthy();
    expect(screen.getAllByText("₹30,000").length).toBeGreaterThan(1);
    expect(screen.getByText("₹20,000")).toBeTruthy();
  });

  it("shows a dash, not zero, when nothing is known to repeat", async () => {
    serve(report({ total: null, committed: null, regular: null, groups: [], people: [], months: [], items: [], card: null }));
    show();
    await screen.findByText(/No payment repeats/);
    expect(screen.queryByText(/₹0/)).toBeNull();
    expect(screen.getAllByText("—").length).toBeGreaterThan(2);
  });

  it("says a payment is missing only when the statement covers the day", async () => {
    serve(report({
      items: [
        item({ standing: "missed" }),
        item({ id: 8, name: "Sample Power", group: "bills", standing: "no_statement", statements_end: "2026-11-30" }),
      ],
    }));
    show();
    expect(await screen.findAllByText(/not seen/)).toHaveLength(1);
    expect(screen.getAllByText(/statements end/)).toHaveLength(1);
  });

  it("counts an offered payment when told to", async () => {
    serve(report({ maybe: [item({ id: 9, name: "To Asha", group: "loan", why: "own_account" })] }));
    show();
    fireEvent.click(await screen.findByRole("button", { name: /^Yes, count it: To Asha as Loan EMI/ }));
    await waitFor(() => expect(sent).toEqual([
      { url: "/api/bank/recurring", body: { txn_id: 9, kind: "loan", every: "monthly" } },
    ]));
    expect(await screen.findByRole("button", { name: "Undo" })).toBeTruthy();
  });

  it("hides amounts, payees and account digits in privacy mode", async () => {
    serve(report());
    const { container } = show(true);
    const details = await screen.findByRole("button", { name: /^Details/ });
    fireEvent.click(details);
    expect(within(container).queryByText(/Landlord|30,000|1111/)).toBeNull();
    expect(container.innerHTML).not.toMatch(/Landlord|1111/);
  });
});
