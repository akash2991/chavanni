import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { openPart } from "../testParts";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { Insurance, InsuranceRow, Paper, Policy } from "../components/insurance/insuranceText";
import { InsurancePage } from "./InsurancePage";

const policy = (over: Partial<Policy>): Policy => ({
  id: 1, type: "lic", chosen: false, insurer: "LIC", last4: "", owner_id: "a", owner_label: "Asha", state: "current", every: "yearly",
  last_amount: "9000.00", last_paid: "2026-03-05", amount: "9000.00", yearly: "9000.00", next_expected: "2027-03-05", standing: "on_time", due_unseen: null, said_month: null, separated: false, due_exact: false, paper: null,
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
  localStorage.clear();
  cleanup();
  vi.unstubAllGlobals();
});
const show = async (privacy = false, owner = "", part = "Policies") => {
  render(<InsurancePage privacy={privacy} owner={owner} onOpenHolding={vi.fn()} onOpenReconcile={vi.fn()} />);
  await screen.findByRole("navigation", { name: "Parts of Insurance" });
  if (part !== "Policies") openPart(part);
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

it("shows the total and its parts in one card, by type or by person", async () => {
  const cost = (yearly: string) => ({ monthly: "0.00", yearly, count: 1 });
  served = { ...DATA, owners: [
    { owner_id: "a", owner_label: "Asha", ...cost("6000.00") }, { owner_id: "b", owner_label: "Ravi", ...cost("3000.00") },
  ] };
  await show();
  const card = screen.getByRole("group", { name: "Premiums a year" });
  expect(card.textContent).toMatch(/9,000.*LIC.*9,000/);
  expect(card.textContent).not.toContain("Ravi");
  fireEvent.click(within(card).getByText("By person"));
  expect(card.textContent).toMatch(/9,000.*Asha.*6,000.*Ravi.*3,000/);
  expect(card.textContent).not.toContain("LIC");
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

const paper = (over: Partial<Paper>): Paper => ({
  id: 3, name: "Sample Plan", insured_id: "b", insured_label: "Ravi", also_covers: [], source: "policy", covers: [], files: [], review: null,
  premium: { amount: "12000.00", every: "yearly", first_due: "2020-01-15", last_due: "2025-01-15" },
  facts: [{ key: "nominee", money: false, text: "Sample Nominee", document: "schedule.pdf", file_id: "policy-1", page: 2 }],
  due_count: 6, due_total: "72000.00", seen_count: 1, seen_total: "12000.00", missing_years: [], received: "90000.00", gain: "18000.00",
  matured: true, finished: "matured", cover_ended: null, later_policy: false, ...over,
});

it("sets maturity money against the premiums the papers tell, and names who paid", async () => {
  served = { ...DATA, policies: [policy({ state: "ended", paper: paper({}), last4: "1234" })] };
  await show();
  const card = screen.getByRole("group", { name: "LIC, Sample Plan ••1234, Ravi" });
  expect(card.textContent).toMatch(/Ravi, paid by Asha/);
  expect(card.textContent).toMatch(/6 premiums due by the papers₹72,000.*1 premium seen in the bank₹12,000.*Received₹90,000.*less premiums₹18,000/);
});

it("shows a policy to someone else it covers, and says it isn't their cost", async () => {
  const shared = paper({ also_covers: [{ id: "c", label: "Meera" }] });
  served = { ...DATA, total: null, types: [], policies: [policy({ type: "health", paper: shared })] };
  await show(false, "c");
  expect(document.body.textContent).toContain("Ravi, also covers Meera, paid by Asha");
  expect(document.body.textContent).toContain("Also covered by Ravi's health policy, not counted here.");
});

it("says why nothing more is due", async () => {
  const last = { finished: "last_unseen" as const, matured: false };
  const due = { state: "ended" as const, next_expected: null };
  served = { ...DATA, policies: [
    policy({ ...due, insurer: "First Life", paper: paper({ id: 1, finished: "all_paid", matured: false }) }),
    policy({ ...due, insurer: "Second Life", due_exact: true, due_unseen: "2025-01-15", paper: paper({ id: 2, ...last }) }),
    policy({ ...due, insurer: "Third Life", paper: paper({ id: 3, facts: [{ key: "maturity_date", money: false, text: "2025-02-03", document: null, file_id: null, page: null }] }) }),
  ] };
  await show();
  const text = (name: string) => screen.getByRole("group", { name: new RegExp(`^${name}`) }).textContent;
  expect(text("First Life")).toContain("All premiums paid.");
  expect(text("First Life")).not.toMatch(/next/);
  expect(text("Second Life")).toContain("The last premium was due 15 Jan 2025, no payment found.");
  expect(text("Third Life")).toContain("Matured 3 Feb 2025.");
});

it("shows no gain, and which years are missing, when a premium isn't known", async () => {
  served = { ...DATA, policies: [policy({ state: "ended", paper: paper({ due_total: null, gain: null, missing_years: [2023, 2024] }) })] };
  await show();
  const card = screen.getByRole("group", { name: "LIC, Sample Plan, Ravi" }).textContent;
  expect(card).toMatch(/less premiums—/);
  expect(card).toContain("Not known: the premium of 2023, 2024.");
});

it("marks points to watch, and shows them as plain text with their page", async () => {
  const review = {
    date: "2026-12-01", by: "Sample Reader", covers: [], alternatives: [],
    watch: [{ text: "<b>Room</b> limit", document: "terms.pdf", file_id: "policy-1", page: 23 }],
  };
  served = { ...DATA, policies: [policy({
    id: null, type: "health", state: "paper", last_amount: null, last_paid: null, amount: null, yearly: null, next_expected: null, standing: null,
    paper: paper({ review, source: "wording", premium: null, due_count: 0, due_total: null, seen_count: 0, received: null, gain: null, matured: false }),
  })] };
  await show();
  const card = screen.getByRole("group", { name: "LIC, Sample Plan, Ravi" });
  expect(card.textContent).toContain("1 point to watch");
  expect(card.textContent).toContain("doesn't say who is covered");
  fireEvent.click(within(card).getByRole("button", { name: /^Details/ }));
  expect(card.textContent).toContain("<b>Room</b> limit");
  expect(card.textContent).toContain("Not professional advice");
  expect(within(card).getByRole("button", { name: "View page 23" })).toBeTruthy();
});

it("hides what the papers say in privacy mode", async () => {
  served = { ...DATA, policies: [policy({ state: "current", paper: paper({}), last4: "1234" })] };
  await show(true);
  fireEvent.click(screen.getAllByRole("button", { name: /^Details/ })[0]);
  expect(document.body.textContent).not.toMatch(/₹\s?\d|Sample Nominee|Sample Plan|1234/);
});

it("filters by type and by what a payment is, and doesn't call an unproven payout maturity money", async () => {
  await show(false, "", "Payments");
  expect(screen.getByText(/From a life insurer · Needs a type/)).toBeTruthy();
  press("What to show", "Claims");
  expect(screen.getByText(/Reimbursement received · Health/)).toBeTruthy();
  expect(screen.queryByText(/From a life insurer · Needs/)).toBeNull();
  press("Type of insurance", "LIC");
  expect(screen.getByText("No payment fits these filters and dates.")).toBeTruthy();
  // The type chosen stays on for the other parts, and the strip stays where it is.
  openPart("Claims");
  expect(screen.getByText(/No claim recorded here/)).toBeTruthy();
  press("Type of insurance", "All");
  expect(screen.getByRole("region", { name: "Claims" }).textContent).toContain("Sample stay");
  openPart("Policies");
  expect(screen.getByRole("region", { name: "LIC" })).toBeTruthy();
  expect(screen.queryByLabelText("What to show")).toBeNull();
});

it("saves a premium without the marks typed in its amount", async () => {
  await show(false, "", "Entered by hand");
  fireEvent.click(screen.getByRole("button", { name: "Add a premium" }));
  fireEvent.change(screen.getByLabelText("Insurer"), { target: { value: "Sample Motor" } });
  fireEvent.change(screen.getByLabelText("Premium (₹)"), { target: { value: "₹11,250" } });
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(posted).toHaveLength(1));
  expect(posted[0]).toMatchObject({ pan_id: "a", insurer: "Sample Motor", amount: "11250", every: "yearly", last4: "" });
});

it("links a suggested payment only when asked, and keeps the rest of the claim", async () => {
  await show(false, "", "Claims");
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
  for (const part of ["Policies", "Claims", "Payments", "Entered by hand"]) {
    openPart(part);
    expect(document.body.textContent).not.toMatch(/₹\s?\d|1111|Sample Health|Sample stay/);
  }
});
