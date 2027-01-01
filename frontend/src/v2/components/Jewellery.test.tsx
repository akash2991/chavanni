import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { components } from "../../api/schema";
import { Jewellery } from "./Jewellery";

type Jewels = components["schemas"]["JewelleryResponse"];

const money = (over: Partial<Jewels["total"]["money"]> = {}): Jewels["total"]["money"] => ({
  gold: "55000.00", diamonds: "20000.00", other_stones: "0.00", stones: "20000.00", making: "5000.00", other: "0.00",
  making_and_other: "5000.00", tax: "2400.00", total: "82400.00", ...over,
});
const ring: Jewels["purchases"][number] = {
  shop: "Sample Jewellers", number: "S-1", day: "2025-06-10", weights: [{ carat: "18", grams: "11.000", rate: "5000.00" }], grams_22: "9.000", money: money(), paid: [], note: "", doubts: [],
  items: [{ what: "Ring", pieces: 1, carat: "18", grams: "11.000", rate: "5000.00", grams_22: "9.000", money: money({ tax: "0.00" }) }],
};
const DATA: Jewels = {
  purchases: [ring],
  total: {
    weights: [{ carat: "18", grams: "11.000", rate: null }], grams_22: "9.000", grams_unknown: "2.000", diamond_carats: "0.500", money: money(), old_gold: "5000.00", vouchers: "0.00",
  },
  scheme: [
    { shop: "Sample Jewellers", days: ["2025-06-10", "2025-06-11"], used: "79310.00", paid_back: "10000.00", paid: "60000.00", instalments: 2, difference: "-19310.00", note: "Maybe ₹19,310 by card." },
    { shop: "Sample Jewellers", days: ["2024-06-10"], used: "500.00", paid_back: "0.00", paid: null, instalments: 0, difference: null, note: "" },
  ],
  scheme_total: { used: "79810.00", paid: null, difference: null, waiting: "7000.00" },
  not_as_held: [],
};
let served: Jewels;
beforeEach(() => {
  served = DATA;
  localStorage.clear();
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(served), { status: 200, headers: { "Content-Type": "application/json" } })));
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
const show = async (privacy = false) => {
  render(<Jewellery panId="" refreshToken={1} privacy={privacy} />);
  return screen.findByRole("region", { name: "Jewellery bought" });
};

it("has the four figures, and every part of a purchase in its row", async () => {
  const card = await show();
  const figure = (name: string) => within(card).getByRole("group", { name }).textContent;
  expect(figure("Total paid")).toMatch(/82,400.*with ₹5,000.* in old gold/);
  expect(figure("Diamonds")).toMatch(/20,000.*0\.500 carat/);
  expect(figure("Weight in 22 carat")).toMatch(/9\.000 g.*and 2 g of unknown purity/);
  const table = within(card).getByRole("table", { name: "Purchases" });
  expect(within(table).getAllByRole("row")[1].textContent).toBe(
    "10 Jun 202511.000 g 18K₹5,000₹55,000.00₹20,000.00₹5,000.00₹2,400.00₹82,400.009.000 g"
  );
  expect(table.textContent).not.toContain("Ring");
  fireEvent.click(within(table).getByRole("button", { name: /Items bought on/ }));
  expect(table.textContent).toContain("Ring11.000 g 18K₹5,000₹55,000.00");
});

it("sets scheme money beside the bank, and never fills in what isn't known", async () => {
  const card = await show();
  fireEvent.click(within(card).getByRole("button", { name: "Scheme payments" }));
  const rows = within(within(card).getByRole("table", { name: "Scheme payments" })).getAllByRole("row").map((r) => r.textContent);
  expect(rows[1]).toMatch(/^10 to 11 Jun 2025₹79,310₹10,000 of it paid back₹60,0002 payments−₹19,310/);
  expect(rows[2]).toBe("Not proven: Maybe ₹19,310 by card.");
  expect(rows[3]).toMatch(/₹500——$/);
  expect(rows[4]).toMatch(/^All₹79,810——$/);
  expect(card.textContent).toContain("wasn't found in the bank");
  expect(card.textContent).toContain("₹7,000 more was paid in since");
});

it("names an invoice whose printed figures don't follow from each other", async () => {
  served = { ...DATA, purchases: [{ ...ring, doubts: ["Ring: 11 g at 5001 is 55011.00, not 55000.00"] }] };
  const card = await show();
  expect(card.textContent).toContain("Invoice S-1 of 10 Jun 2025 doesn't add upRing: 11 g at 5001");
});

it("warns when the holding has other gold, and hides amounts in privacy mode", async () => {
  served = { ...DATA, not_as_held: [{ holding: "Gold jewellery", grams: "9.000", gold: "55000.00", held_grams: null, held_cost: null }] };
  const card = await show(true);
  expect(card.textContent).toContain("“Gold jewellery” doesn't match these invoices");
  expect(card.textContent).toContain("net worth leaves this gold out");
  fireEvent.click(within(card).getByRole("button", { name: "Scheme payments" }));
  expect(card.textContent).not.toMatch(/82,400|55,000|79,310|19,310/);
});

it("is nothing without an invoice", async () => {
  served = { ...DATA, purchases: [], scheme: [] };
  const { container } = render(<Jewellery panId="" refreshToken={1} privacy={false} />);
  await vi.waitFor(() => expect(fetch).toHaveBeenCalled());
  expect(container.textContent).toBe("");
});
