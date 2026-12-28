import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { Insurance, InsuranceRow, Policy } from "../components/insurance/insuranceText";
import { InsurancePage } from "./InsurancePage";

const policy = (over: Partial<Policy>): Policy => ({
  id: 1, type: "lic", chosen: false, insurer: "LIC", last4: "", owner_id: "a", owner_label: "Asha", state: "current", every: "yearly",
  last_amount: "9000.00", last_paid: "2026-03-05", amount: "9000.00", yearly: "9000.00", next_expected: "2027-03-05", standing: "on_time", due_unseen: null, said_month: null, separated: false,
  statements_end: null, estimated: false, payments: [], ...over,
});
const row = (over: Partial<InsuranceRow>): InsuranceRow => ({
  txn_id: 5, premium_id: null, day: "2026-02-01", amount: "4000.00", account: "Sample Bank ••1111", owner_label: "Asha", direction: "in",
  what: "claim", sure: false, type: "health", chosen: false, insurer: "Sample Health", claim_id: null, ...over,
});
const DATA: Insurance = {
  has_statements: true, range: { period: "1Y", start: "2025-12-28", end: "2026-12-28", data_from: null },
  total: { monthly: "750.00", yearly: "9000.00", count: 1 }, types: [{ type: "lic", monthly: "750.00", yearly: "9000.00", count: 1 }], owners: [],
  policies: [
    policy({}), policy({ id: 2, type: null, insurer: "Sample General", state: "maybe", next_expected: null }),
    policy({ id: 3, insurer: "LIC", state: "ended", last_amount: "1234.00", yearly: null }),
  ],
  rows: [row({}), row({ txn_id: 6, what: "maturity", type: null, insurer: "Life Insurance", amount: "90000.00" })],
  sums: [
    { type: "all", premium: "0.00", claim: "4000.00", maturity: "90000.00", premium_refund: "0.00", received: "94000.00", count: 2 },
    { type: "health", premium: "0.00", claim: "4000.00", maturity: "0.00", premium_refund: "0.00", received: "4000.00", count: 1 },
  ],
  needs_type: [row({ txn_id: 6, what: "maturity", type: null, insurer: "Life Insurance", amount: "90000.00" })],
  claims: [{
    id: 9, owner_id: "a", owner_label: "Asha", type: "health", insurer: "Sample Health", about: "Sample stay", day: "2026-01-20",
    status: "sent", amount: "6000.00", received: null, waiting: "6000.00", less: null, payments: [],
    suggested: [{ txn_id: 5, premium_id: null, day: "2026-02-01", amount: "4000.00", account: "Sample Bank ••1111", owner_label: "Asha" }],
  }],
  by_hand: [], people: [{ pan_id: "a", label: "Asha" }],
};

let posted: unknown[];
let served: Insurance;
beforeEach(() => {
  posted = [];
  served = DATA;
  vi.stubGlobal("fetch", vi.fn(async (_url: string, init?: RequestInit) => {
    if (init?.method === "POST") posted.push(JSON.parse(String(init.body)));
    return new Response(JSON.stringify(init?.method === "POST" ? { changed: 1, undo: "u" } : served), {
      status: 200, headers: { "Content-Type": "application/json" },
    });
  }));
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
const show = async (privacy = false) => {
  render(<InsurancePage privacy={privacy} owner="" onOpenHolding={vi.fn()} onOpenReconcile={vi.fn()} />);
  await screen.findByRole("heading", { name: "Payments" });
};
const press = (group: string, name: string) => fireEvent.click(within(screen.getByLabelText(group)).getByText(name));

it("has all four sections, and says what is missing in an empty one", async () => {
  await show();
  for (const name of ["Health", "Car", "Term", "LIC"]) expect(screen.getByRole("region", { name })).toBeTruthy();
  expect(screen.queryByRole("region", { name: "Other" })).toBeNull();
  expect(screen.getByRole("region", { name: "Car" }).textContent).toContain("No car premium found");
  // One without a type isn't lost, and says why it isn't counted.
  expect(screen.getByRole("region", { name: "Type not known" }).textContent).toMatch(/Sample General.*next —.*Not counted/);
  expect(document.body.textContent).not.toContain("1,234");
  fireEvent.click(screen.getByRole("button", { name: /^Show 1 that ended/ }));
  expect(document.body.textContent).toContain("1,234");
});

it("says when a premium wasn't found, and believes a person who said it was paid", async () => {
  served = { ...DATA, policies: [
    policy({ insurer: "First Life", next_expected: null, due_unseen: "2026-01-17", standing: "missed" }),
    policy({ id: 2, insurer: "Second Life", last_paid: "2025-01-16", next_expected: "2027-01-01", said_month: "2026-01", standing: "unseen" }),
  ] };
  await show();
  const first = screen.getByRole("group", { name: "First Life, Asha" }).textContent;
  expect(first).toMatch(/Due about 17 Jan.*no payment found/);
  expect(first).not.toContain("next");
  const second = screen.getByRole("group", { name: "Second Life, Asha" }).textContent;
  expect(second).toMatch(/Paid Jan\w* 2026, as you said · next about Jan\w* 2027/);
  expect(second).not.toContain("no payment found");
});

it("tells the premiums of two policies apart", async () => {
  const paid = (txn_id: number, day: string) => ({ txn_id, premium_id: null, day, amount: "9000.00", account: "Sample Bank ••1111", owner_label: "Asha" });
  served = { ...DATA, policies: [policy({ payments: [paid(1, "2026-03-05"), paid(7, "2025-03-05")] })] };
  await show();
  fireEvent.click(screen.getByRole("button", { name: /^Details.*LIC/ }));
  fireEvent.click(screen.getByRole("button", { name: /^Two policies/ }));
  fireEvent.click(screen.getByRole("checkbox", { name: /5 Mar 2025/ }));
  fireEvent.click(screen.getByRole("button", { name: "Make them another policy" }));
  await waitFor(() => expect(posted).toEqual([{ txn_ids: [7], clear: false }]));
});

it("filters by type and by what a payment is, and doesn't call an unproven payout maturity money", async () => {
  await show();
  expect(screen.getByText(/From a life insurer · Needs a type/)).toBeTruthy();
  press("What to show", "Claims");
  expect(screen.queryByRole("region", { name: "LIC" })).toBeNull();
  expect(screen.getByText(/Reimbursement received · Health/)).toBeTruthy();
  expect(screen.queryByText(/From a life insurer · Needs/)).toBeNull();
  expect(screen.getByRole("region", { name: "Claims" }).textContent).toContain("Sample stay");
  press("Type of insurance", "LIC");
  expect(screen.getByText(/No claim recorded here/)).toBeTruthy();
  expect(screen.getByText("No payment fits these filters and dates.")).toBeTruthy();
});

it("saves a premium without the marks typed in its amount", async () => {
  await show();
  fireEvent.click(screen.getByRole("button", { name: "Add a premium" }));
  fireEvent.change(screen.getByLabelText("Insurer"), { target: { value: "Sample Motor" } });
  fireEvent.change(screen.getByLabelText("Premium (₹)"), { target: { value: "₹11,250" } });
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(posted).toHaveLength(1));
  expect(posted[0]).toMatchObject({ pan_id: "a", insurer: "Sample Motor", amount: "11250", every: "yearly", last4: "" });
});

it("links a suggested payment only when asked, and keeps the rest of the claim", async () => {
  await show();
  const claims = screen.getByRole("region", { name: "Claims" });
  // Nothing linked isn't nothing received.
  expect(claims.textContent).toMatch(/Received—Still waiting/);
  fireEvent.click(within(claims).getByRole("button", { name: /^Link: Asha/ }));
  await waitFor(() => expect(posted).toHaveLength(1));
  expect(posted[0]).toEqual({
    id: 9, pan_id: "a", type: "health", insurer: "Sample Health", about: "Sample stay", day: "2026-01-20", amount: "6000.00", status: "sent", payments: [5],
  });
});

it("hides amounts, insurers and account digits in privacy mode", async () => {
  await show(true);
  expect(document.body.textContent).not.toMatch(/₹\s?\d|1111|Sample Health|Sample stay/);
});
