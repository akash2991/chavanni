import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { openPart } from "../testParts";
import { afterEach, describe, expect, it, vi } from "vitest";
import { RecurringPage } from "./RecurringPage";

vi.mock("../../charts/LedgerChart", () => ({
  LedgerChart: ({ title, tableRows }: { title: string; tableRows: string[][] }) => (
    <section aria-label={title}>{tableRows.map((r) => r.join(" ")).join("; ")}</section>
  ),
}));

const more_amount = (more: { latest?: string }) => more.latest ?? "30000.00";
const item = (more: { latest?: string } & Record<string, unknown> = {}) => ({
  id: 7, name: "Sample Landlord", group: "rent", kind: "", every: "monthly", latest: "30000.00", average: null,
  several_a_month: false, amount: more_amount(more), estimated: "", counted: 0, covered_months: 12, said_month: "", monthly_cost: "30000.00", yearly_cost: "360000.00", first_paid: "2026-01-02",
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
  card: { monthly: "20000.00", yearly: "240000.00", months: 12 }, by_card: [], by_card_cost: null, behind: [], items: [item()], maybe: [], stopped: [], dismissed: [],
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
const open = async (part: string) => {
  await screen.findByRole("navigation", { name: "Parts of Recurring" });
  openPart(part);
};

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.unstubAllGlobals();
});

describe("RecurringPage", () => {
  it("shows the minimum, what must be paid, and card bills beside it", async () => {
    serve(report());
    show();
    expect(await screen.findByText("Card bills, average")).toBeTruthy();
    expect(screen.getByRole("group", { name: "Minimum a year" }).textContent).toMatch(/₹3,60,000.*₹30,000 a month/);
    expect(screen.getByText("₹2,40,000")).toBeTruthy();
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
    await open("Must pay");
    expect(await screen.findAllByText(/not seen/)).toHaveLength(1);
    expect(screen.queryByText("Statement needed")).toBeNull();
    openPart("Regular");
    expect(screen.getAllByText("Statement needed")).toHaveLength(1);
  });

  it("says why a finished policy stopped", async () => {
    serve(report({ stopped: [item({ id: 9, name: "Sample Life", group: "insurance", every: "yearly", standing: "stopped", finished: "all_paid" })] }));
    show();
    await open("Stopped and add");
    expect(await screen.findByText(/last paid 2 Dec.* · all premiums paid/)).toBeTruthy();
  });

  it("counts an offered payment when told to", async () => {
    serve(report({ maybe: [item({ id: 9, name: "To Asha", group: "loan", why: "own_account" })] }));
    show();
    await open("To confirm");
    fireEvent.click(await screen.findByRole("button", { name: /^Yes, count it: To Asha as Loan EMI/ }));
    await waitFor(() => expect(sent).toEqual([
      { url: "/api/bank/recurring", body: { txn_id: 9, kind: "loan", every: "monthly" } },
    ]));
    expect(await screen.findByRole("button", { name: "Undo" })).toBeTruthy();
  });

  it("hides amounts, payees and account digits in privacy mode", async () => {
    serve(report());
    const { container } = show(true);
    await open("Must pay");
    const details = await screen.findByRole("button", { name: /^Details/ });
    fireEvent.click(details);
    for (const part of ["By month", "Must pay", "Regular", "To confirm", "Stopped and add"]) {
      openPart(part);
      expect(within(container).queryByText(/Landlord|30,000|1111/)).toBeNull();
      expect(container.innerHTML).not.toMatch(/Landlord|1111/);
    }
  });

  it("switches every cost to a month's share, and remembers it", async () => {
    serve(report({ items: [item({ latest: "4500.00", every: "quarterly", monthly_cost: "1500.00", yearly_cost: "18000.00" })] }));
    const first = show();
    await open("Must pay");
    const card = () => screen.getByRole("group", { name: "Sample Landlord" });
    await waitFor(() => expect(card().textContent).toMatch(/₹4,500 every 3 months.*₹18,000 a year/));
    fireEvent.click(screen.getByRole("button", { name: "Per month" }));
    expect(card().textContent).toMatch(/₹4,500 every 3 months.*₹1,500 a month/);
    expect(screen.getByRole("group", { name: "Minimum a month" })).toBeTruthy();
    first.unmount();
    show();
    expect(await screen.findByRole("group", { name: "Minimum a month" })).toBeTruthy();
  });

  it("asks about a premium that may be paid by card, and sends what was typed", async () => {
    const asked = item({ id: 9, name: "Sample Life", group: "insurance", every: "yearly", standing: "stopped" });
    serve(report({ by_card: [asked], by_card_cost: cost }));
    show();
    await open("To confirm");
    fireEvent.click(await screen.findByRole("button", { name: /^Still paying: Sample Life/ }));
    fireEvent.change(screen.getByLabelText(/Last amount/), { target: { value: "₹31,000.50" } });
    fireEvent.change(screen.getByLabelText(/Month paid/), { target: { value: "2026-01" } });
    fireEvent.click(screen.getByRole("button", { name: "Count it" }));
    await waitFor(() => expect(sent.map((s) => s.body)).toEqual([
      { txn_id: 9, kind: "insurance", every: "yearly", unseen: "paying", amount: "31000.50", paid_month: "2026-01" },
    ]));
  });

  it("gives a card at most one mark", async () => {
    serve(report({ items: [item({ standing: "unseen", estimated: "tax_removed", said_month: "" })] }));
    show();
    await open("Must pay");
    expect(await screen.findByText("Estimated")).toBeTruthy();
    expect(screen.queryByText("Not seen in bank")).toBeNull();
  });
});
