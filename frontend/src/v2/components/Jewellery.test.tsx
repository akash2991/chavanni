import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { components } from "../../api/schema";
import { Jewellery } from "./Jewellery";

type Shop = components["schemas"]["JewelleryShopDto"];

const money = (over: Partial<Shop["total"]["money"]> = {}): Shop["total"]["money"] => ({
  gold: "55000.00", diamonds: "20000.00", other_stones: "0.00", stones: "20000.00", making: "5000.00", other: "0.00",
  making_and_other: "5000.00", tax: "2400.00", total: "82400.00", ...over,
});
const ring: Shop["purchases"][number] = {
  number: "S-1", day: "2025-06-10", weights: [{ carat: "18", grams: "11.000", rate: "5000.00" }], grams_22: "9.000", money: money(), paid: [], said_paid: [], note: "", doubts: [],
  items: [{ what: "Ring", pieces: 1, carat: "18", grams: "11.000", rate: "5000.00", grams_22: "9.000", money: money({ tax: "0.00" }) }],
};
const DATA: Shop = {
  name: "Sample Jewellers",
  purchases: [ring],
  total: {
    weights: [{ carat: "18", grams: "11.000", rate: null }], grams_22: "9.000", grams_unknown: "2.000", diamond_carats: "0.500", money: money(),
    shares: { gold: "66.7", stones: "24.3", making: "6.1", tax: "2.9", other: "0.0" }, cash: "0.00", old_gold: "5000.00", vouchers: "0.00",
  },
  returns: {
    worth: "90000.00",
    everything: { cost: "82400.00", gain: "7600.00", gain_pct: "9.2", xirr_pct: "6.1", xirr_annualised: true },
    gold_only: { cost: "55000.00", gain: "35000.00", gain_pct: "63.6", xirr_pct: "38.9", xirr_annualised: true },
  },
  scheme: [
    { days: ["2025-06-10", "2025-06-11"], used: "79310.00", rest: [{ by: "cash", amount: "18000.00" }, { by: "card", amount: "3090.00" }], paid_back: "10000.00", paid: "60000.00", instalments: 2, difference: "-19310.00", note: "Maybe ₹19,310 by card." },
    { days: ["2024-06-10"], used: "500.00", rest: [], paid_back: "0.00", paid: null, instalments: 0, difference: null, note: "" },
  ],
  scheme_total: { used: "79810.00", rest: [{ by: "cash", amount: "18000.00" }, { by: "card", amount: "3090.00" }], paid: null, difference: null, waiting: "7000.00" },
  not_as_held: null,
};
let served: Shop[];
beforeEach(() => {
  served = [DATA];
  localStorage.clear();
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ shops: served }), { status: 200, headers: { "Content-Type": "application/json" } })));
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
const show = async (privacy = false) => {
  render(<Jewellery panId="" refreshToken={1} privacy={privacy} />);
  return screen.findByRole("region", { name: "Sample Jewellers" });
};

it("has every part of the total with its share, and every part of a purchase in its row", async () => {
  const card = await show();
  const figure = (name: string) => within(card).getByRole("group", { name }).textContent;
  expect(figure("Total paid")).toMatch(/82,400.*with ₹5,000 old gold/);
  expect(figure("Gold")).toMatch(/55,000.*66\.7%/);
  expect(figure("Stones")).toMatch(/20,000.*24\.3%0\.500 carat of diamonds$/);
  expect(figure("Tax")).toMatch(/2,400.*2\.9%/);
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
  expect(rows[2]).toBe("+ ₹18,000 cash, ₹3,090 cardNot proven: Maybe ₹19,310 by card.");
  expect(rows[3]).toMatch(/₹500——$/);
  expect(rows[4]).toMatch(/^All₹79,810——$/);
  expect(rows[5]).toBe("+ ₹18,000 cash, ₹3,090 card");
  expect(card.textContent).toContain("wasn't found in the bank");
  expect(card.textContent).toContain("₹7,000 more was paid in since");
});

it("names an invoice whose printed figures don't follow from each other", async () => {
  served = [{ ...DATA, purchases: [{ ...ring, doubts: ["Ring: 11 g at 5001 is 55011.00, not 55000.00"] }] }];
  const card = await show();
  expect(card.textContent).toContain("Invoice S-1 of 10 Jun 2025 doesn't add upRing: 11 g at 5001");
});

it("warns when the holding has other gold, and hides amounts in privacy mode", async () => {
  const unknown = { gain: null, gain_pct: null, xirr_pct: null, xirr_annualised: true };
  served = [{
    ...DATA, not_as_held: { holding: "Gold jewellery", grams: "9.000", cost: "82400.00", held_grams: null, held_cost: null },
    returns: { worth: null, everything: { cost: "82400.00", ...unknown }, gold_only: { cost: "55000.00", ...unknown } },
  }];
  const card = await show(true);
  expect(card.textContent).toContain("“Gold jewellery” doesn't match these invoices");
  expect(card.textContent).toContain("net worth leaves this gold out");
  expect(within(card).getByRole("group", { name: "Gold worth now" }).textContent).toBe("Gold worth now—");
  expect(within(card).getByRole("row", { name: /Everything paid/ }).textContent).toMatch(/——$/);
  fireEvent.click(within(card).getByRole("button", { name: "Scheme payments" }));
  expect(card.textContent).not.toMatch(/82,400|55,000|79,310|19,310|18,000|3,090/);
});

it("has the gain on everything paid, and on the gold alone", async () => {
  const card = await show();
  expect(within(card).getByRole("group", { name: "Gold worth now" }).textContent).toContain("₹90,000");
  expect(within(card).getByRole("row", { name: /Everything paid/ }).textContent).toMatch(/82,400.*\+₹7,600.*9\.2%.*6\.1%/);
  expect(within(card).getByRole("row", { name: /Gold only/ }).textContent).toMatch(/55,000.*\+₹35,000.*63\.6%.*38\.9%/);
  expect(card.textContent).toContain("Stones, making charge and tax count as lost.");
});

it("says how a part was really paid, beside what the invoice prints", async () => {
  const said_paid: Shop["purchases"][number]["said_paid"] = [
    { by: "cash", amount: "16000.00", instead_of: "old_gold" }, { by: "scheme", amount: "34000.00", instead_of: "old_gold" },
  ];
  served = [{ ...DATA, purchases: [{ ...ring, said_paid }] }];
  const table = within(await show()).getByRole("table", { name: "Purchases" });
  fireEvent.click(within(table).getByRole("button", { name: /Items bought on/ }));
  expect(table.textContent).toContain("You said ₹16,000 cash, ₹34,000 scheme money. The invoice says old gold.");
});

it("shows five purchases until all are asked for, and always their total", async () => {
  served = [{ ...DATA, purchases: Array.from({ length: 7 }, (_, n) => ({ ...ring, number: `S-${n}` })) }];
  const card = await show();
  const rows = () => within(within(card).getByRole("table", { name: "Purchases" })).getAllByRole("row");
  expect(rows()).toHaveLength(1 + 5 + 1);
  expect(rows()[6].textContent).toMatch(/^7 purchases/);
  fireEvent.click(within(card).getByRole("button", { name: "Show all 7" }));
  expect(rows()).toHaveLength(1 + 7 + 1);
});

it("has a card for each jeweller, and holds back what is under them until it knows", async () => {
  served = [DATA, { ...DATA, name: "Made-up Gold House" }];
  render(<Jewellery panId="" refreshToken={1} privacy={false}><p>Holdings</p></Jewellery>);
  expect(screen.getByText("Holdings").closest("[hidden]")).not.toBeNull();
  await screen.findByRole("region", { name: "Made-up Gold House" });
  expect(screen.getByRole("region", { name: "Sample Jewellers" })).toBeTruthy();
  expect(screen.getByText("Holdings").closest("[hidden]")).toBeNull();
});

it("is only what is under it without an invoice", async () => {
  served = [];
  const { container } = render(<Jewellery panId="" refreshToken={1} privacy={false}><p>Holdings</p></Jewellery>);
  await vi.waitFor(() => expect(container.textContent).toBe("Holdings"));
});
