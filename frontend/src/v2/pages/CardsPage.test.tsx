import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { Card, CardPayment, Cards } from "../components/cards/cardText";
import { CardsPage } from "./CardsPage";

const ASHA = { owner_id: "a", owner_label: "Asha" };
const RAVI = { owner_id: "r", owner_label: "Ravi" };
const card = (over: Partial<Card>): Card => ({
  id: 0, bank: "Sample Bank", last4: "7890", through: "", payers: [ASHA], last_paid: "2026-11-10", last_amount: "4000.00",
  paid: "9000.00", count: 2, ...over,
});
const payment = (over: Partial<CardPayment>): CardPayment => ({
  txn_id: 1, day: "2026-11-10", amount: "4000.00", card_id: 0, account: "Sample Bank ••1111", owner_label: "Asha", ...over,
});
const DATA: Cards = {
  has_statements: true, range: { period: "1Y", start: "2025-12-20", end: "2026-12-20", data_from: "2026-09-01" }, total: "9700.00",
  cards: [card({}), card({ id: 1, bank: "", last4: "", through: "CRED", payers: [RAVI], paid: "700.00", count: 1, last_amount: "700.00" })],
  payers: [ASHA, RAVI],
  months: [
    { month: "2026-09", total: "5000.00", by_card: { "0": "5000.00" }, by_payer: { a: "5000.00" } },
    { month: "2026-10", total: null, by_card: {}, by_payer: {} },
    { month: "2026-11", total: "4700.00", by_card: { "0": "4000.00", "1": "700.00" }, by_payer: { a: "4000.00", r: "700.00" } },
  ],
  payments: [payment({}), payment({ txn_id: 2, day: "2026-11-05", amount: "700.00", card_id: 1, owner_label: "Ravi" }), payment({ txn_id: 3, day: "2026-09-10", amount: "5000.00" })],
  gaps: [{ account: "Sample Bank ••1111", owner_label: "Asha", start: "2026-10-01", end: "2026-10-31" }],
};

let served: Cards;
beforeEach(() => {
  served = DATA;
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(served), { status: 200, headers: { "Content-Type": "application/json" } })));
});
afterEach(() => {
  localStorage.clear();
  cleanup();
  vi.unstubAllGlobals();
});
const show = async (privacy = false) => {
  render(<CardsPage privacy={privacy} themeKey="t" owner="" onOpenHolding={vi.fn()} onOpenReconcile={vi.fn()} />);
  await screen.findByRole("heading", { name: "Credit cards" });
  await screen.findByRole("group", { name: "Card bills paid" }).catch(() => undefined);
};

it("shows each card paid, and says once what isn't known about them", async () => {
  await show();
  expect(screen.getByRole("group", { name: "Card bills paid" }).textContent).toMatch(/9,700.*3 payments, 2 cards.*aren't known until card statements/);
  const named = screen.getByRole("group", { name: "Sample Bank ••7890, Asha" });
  expect(named.textContent).toMatch(/9,000.*Paid by Asha · last ₹4,000/);
  expect(document.body.textContent).not.toMatch(/Owed now|Due date/);
  const unnamed = screen.getByRole("group", { name: "Card paid through CRED, Ravi" });
  expect(unnamed.textContent).toContain("Bank and last four digits not known");
});

it("has a dash, not zero, for a month without a statement, by card or by person", async () => {
  await show();
  const chart = screen.getByRole("heading", { name: "Bills paid each month" }).closest("section")!;
  fireEvent.click(within(chart).getByRole("button", { name: /table/i }));
  const rows = () => within(chart).getAllByRole("row").map((r) => r.textContent);
  expect(rows()[2]).toBe("Oct 2026———");
  expect(rows()[0]).toContain("Card paid through CRED");
  fireEvent.click(within(chart).getByText("Person"));
  expect(rows()[0]).toContain("Ravi");
  expect(screen.getByText(/A bill may be missing/).parentElement!.textContent).toMatch(/1 account without.*Asha, Sample Bank ••1111: 1 Oct.* to 31 Oct/);
});

it("keeps cards not paid in these dates in one closed line, without a zero", async () => {
  served = { ...DATA, cards: [...DATA.cards, card({ id: 2, last4: "2345", paid: "0.00", count: 0, last_paid: "2024-05-10" })] };
  await show();
  const line = screen.getByText("Not paid in this period (1)");
  expect(line.closest("details")!.open).toBe(false);
  expect(line.closest("details")!.textContent).toContain("Sample Bank ••2345 Paid by Asha");
  expect(screen.queryByRole("group", { name: /2345/ })).toBeNull();
  expect(document.body.textContent).not.toMatch(/₹0(?!\d)/);
});

it("hides digits and amounts in privacy mode", async () => {
  await show(true);
  expect(document.body.textContent).not.toMatch(/7890|1111|9,700|4,000/);
});

it("says so when there is no card bill, and doesn't show a zero", async () => {
  served = { ...DATA, total: null, cards: [], payers: [], months: [], payments: [], gaps: [] };
  await show();
  expect(await screen.findByText("No card bill found")).toBeTruthy();
  expect(document.body.textContent).not.toContain("₹0");
});
