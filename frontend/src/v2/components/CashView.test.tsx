import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import CashView from "./CashView";

const EXACT = { state: "exact", label: "Exact", note: null, link_path: null, reasons: [] };
const OLD = { ...EXACT, state: "estimated", label: "Old bank balance", note: "Made-up note.", reasons: [{ code: "bank_balance_old", label: "Old bank balance", note: "n", count: 1, value: null, value_unknown: false, link_path: null }] };
const item = (over: object) => ({
  pan_id: null, instrument_id: null, bank_account_id: null, as_of: null, old: false, note: null,
  market_value: null, share_pct: null, unrealized_gain: null, unrealized_gain_pct: null,
  native_currency: null, native_market_value: null, native_unrealized_gain: null, native_unrealized_gain_pct: null, ...over,
});
const part = (label: string, market_value: string, holdings: object[], over: object = {}) => ({
  label, market_value, share_pct: "33.0", native_currency: null, native_market_value: null, quality: EXACT, holdings, ...over,
});
const CASH = {
  as_of: "2026-12-28", market_value: "20500.00", quality: OLD,
  parts: [
    part("Bank accounts", "11000.00", [item({ bank_account_id: 1, label: "Asha, Sample Bank ••1111", market_value: "11000.00", as_of: "2026-03-31", old: true })], { quality: OLD }),
    part("US wallet", "9000.00", [item({ instrument_id: 7, label: "Asha, Sample Broker US wallet cash", market_value: "9000.00", unrealized_gain: "120.00", unrealized_gain_pct: "1.4" })]),
    part("Cash in hand", "500.00", [item({ instrument_id: 8, pan_id: "id-Asha", label: "Asha, Cash in hand", market_value: "500.00", as_of: "2026-12-01" })]),
  ],
  people: [{ pan_id: "id-Asha", label: "Asha" }, { pan_id: "id-Ravi", label: "Ravi" }],
};

let sent: { url: string; body: unknown }[];
let refuse: string | null;
beforeEach(() => {
  sent = [];
  refuse = null;
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    if (init?.method === "POST") {
      sent.push({ url, body: JSON.parse(String(init.body)) });
      return refuse
        ? new Response(JSON.stringify({ detail: refuse }), { status: 400 })
        : new Response(JSON.stringify({ instrument_id: 8 }), { status: 200, headers: { "Content-Type": "application/json" } });
    }
    return url.startsWith("/api/cash")
      ? new Response(JSON.stringify(CASH), { status: 200, headers: { "Content-Type": "application/json" } })
      : new Response("{}", { status: 500 });
  }));
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const show = async (privacy = false) => {
  const onChanged = vi.fn(async () => {});
  const onNavigate = vi.fn();
  render(<CashView panId="" token={CASH} privacy={privacy} onNavigate={onNavigate} onChanged={onChanged} />);
  await screen.findByRole("group", { name: "Total cash" });
  return { onChanged, onNavigate, hand: screen.getByRole("region", { name: "Cash in hand" }) };
};

it("adds up the three kinds of cash, with a gain only where there is one", async () => {
  const { hand, onNavigate } = await show();
  expect(screen.getByRole("group", { name: "Total cash" }).textContent).toContain("₹20,500");
  const bank = screen.getByRole("region", { name: "Bank accounts" });
  expect(bank.textContent).toMatch(/Old bank balance.*Updated 31 Mar.*Old/);
  expect(screen.getByRole("region", { name: "US wallet" }).textContent).toContain("1.4%");
  for (const card of [bank, hand]) expect(card.textContent).not.toMatch(/₹0|0\.0%|—|XIRR/);
  fireEvent.click(within(bank).getByRole("button", { name: "Open Bank →" }));
  expect(onNavigate).toHaveBeenCalledWith("bank");
});

it("enters a new amount for the same cash, and reloads the figures", async () => {
  const { hand, onChanged } = await show();
  fireEvent.click(within(hand).getByRole("button", { name: "Enter a new amount: Asha, Cash in hand" }));
  const form = within(hand).getByRole("form", { name: "New amount: Asha, Cash in hand" });
  fireEvent.change(within(form).getByLabelText(/Cash there is now/), { target: { value: "1,250.50" } });
  fireEvent.change(within(form).getByLabelText("On"), { target: { value: "2026-12-20" } });
  fireEvent.click(within(form).getByRole("button", { name: "Save" }));
  await waitFor(() => expect(onChanged).toHaveBeenCalledTimes(1));
  expect(sent).toEqual([
    { url: "/api/cash-in-hand", body: { pan_id: "id-Asha", amount: "1250.50", day: "2026-12-20", instrument_id: 8 } },
  ]);
  await waitFor(() => expect(within(hand).queryByRole("form")).toBeNull());
});

it("adds it for a chosen person, and keeps the form when it is refused", async () => {
  refuse = "The date can't be in the future.";
  const { hand, onChanged } = await show();
  fireEvent.click(within(hand).getByRole("button", { name: "Add cash in hand" }));
  const form = within(hand).getByRole("form", { name: "Add cash in hand" });
  expect(within(form).getByText("Person")).toBeTruthy();
  fireEvent.change(within(form).getByLabelText(/Cash there is now/), { target: { value: "10" } });
  fireEvent.click(within(form).getByRole("button", { name: "Save" }));
  expect(await within(form).findByText(refuse)).toBeTruthy();
  expect(sent[0].body).toMatchObject({ instrument_id: null, amount: "10" });
  expect(onChanged).not.toHaveBeenCalled();
});

it("hides amounts and account digits in privacy mode", async () => {
  await show(true);
  expect(document.body.textContent).not.toMatch(/[₹$]\s?\d/);
  expect(document.body.textContent).not.toContain("1111");
});

it("closes the form when another person is chosen, so nothing is saved for the last one", async () => {
  const rest = { token: CASH, privacy: false, onNavigate: vi.fn(), onChanged: vi.fn(async () => {}) };
  const { rerender } = render(<CashView panId="" {...rest} />);
  fireEvent.click(await screen.findByRole("button", { name: "Add cash in hand" }));
  expect(screen.getByRole("form", { name: "Add cash in hand" })).toBeTruthy();
  rerender(<CashView panId="id-Ravi" {...rest} />);
  await screen.findByRole("group", { name: "Total cash" });
  expect(screen.queryByRole("form")).toBeNull();
});
