import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import CashJar from "./CashJar";

const entry = (id: string, over: object = {}) => ({
  id, direction: "in", what: id, amount: "1000.00", day: "2026-05-01", owner_label: "Asha", known: "said", unsure: [],
  less: [], part_of_record: false, problems: [], note: "", instrument_id: null, txn_id: null, balance: "1000.00",
  movable: false, ...over,
});
const JAR = {
  balance: "0.00", counted: { amount: "0.00", day: "2026-12-31" }, missing: "4300.00", unconfirmed: "0.00",
  missing_without_unconfirmed: "4300.00", closed: false, unknown: 0, below_zero_from: null,
  years: ["2026"], financial_years: ["2026-27"], came: "1000.00", went: "5300.00", without_day: 0,
  flows_in: [{ name: "Wages", amount: "1000.00", things: 1, entries: ["Wages"] }],
  flows_out: [
    { name: "Coins", amount: "5000.00", things: 1, entries: ["Coins"] },
    { name: "Gift", amount: "300.00", things: 1, entries: ["Gift"] },
  ],
  entries: [
    entry("Gift", { direction: "out", amount: "300.00", day: null, balance: null, unsure: [{ about: "cash", why: "Maybe by card." }] }),
    entry("Coins", {
      direction: "out", amount: "5000.00", known: "app", instrument_id: 7, balance: "-4000.00",
      less: [{ what: "Paid by card", amount: "250.00" }],
    }),
    entry("Wages"),
  ],
  daily: { count: 2, amount: "14000.00", limit: "10000.00" },
  bank_rows: {
    withdrawn: "25000.00", paid_in: "0.00",
    rows: [{ txn_id: 5, direction: "in", day: "2026-06-01", amount: "25000.00", account: "Sample Bank ••1111", owner_label: "Asha" }],
  },
  not_tracked: [entry("Handed on", { direction: "not_tracked", txn_id: 9, known: "bank", movable: true, note: "Why not", balance: null })],
};

let jar: object;
let asked: string[];
let sent: unknown[];
beforeEach(() => {
  [jar, asked, sent] = [JAR, [], []];
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    if (init?.method === "POST") sent.push(JSON.parse(String(init.body)));
    else asked.push(String(input));
    return new Response(JSON.stringify(jar), { status: 200, headers: { "Content-Type": "application/json" } });
  }));
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const show = async (over: object = {}, privacy = false, panId = "") => {
  jar = { ...JAR, ...over };
  const onNavigate = vi.fn();
  render(<CashJar panId={panId} token={null} privacy={privacy} onNavigate={onNavigate} />);
  const picture = await screen.findByRole("region", { name: "Cash in and out" });
  return { onNavigate, picture, wide: within(screen.getByTestId("jar-wide")), list: within(screen.getByRole("region", { name: "Every entry" })) };
};

it("draws what is unknown as a stream of its own, on the side that lacks it, and in no list", async () => {
  const { wide, list } = await show();
  const side = (name: string) => within(wide.getByRole("list", { name })).getAllByRole("listitem").map((li) => li.textContent);
  expect(side("Cash in")).toEqual([expect.stringMatching(/Wages₹1,000/), expect.stringMatching(/Unknown source₹4,300 · To sort out/)]);
  expect(side("Cash out")).toHaveLength(2);
  expect(wide.queryByRole("button", { name: /Unknown/ })).toBeNull();
  expect(list.queryByText(/Unknown/)).toBeNull();
  expect(wide.getByText("Counted on 31 Dec 2026")).toBeTruthy();
});

it("turns it into an unknown use when more came in, and drops it when all is explained", async () => {
  await show({ missing: "-700.00" });
  const wide = () => within(screen.getByTestId("jar-wide"));
  expect(within(wide().getByRole("list", { name: "Cash out" })).getByText("Unknown use")).toBeTruthy();
  cleanup();
  await show({ missing: "0.00", closed: true });
  expect(wide().queryByText(/Unknown/)).toBeNull();
  expect(wide().getByText("Closed: all of it is explained")).toBeTruthy();
});

it("shows the plain balance without a count, in red words when a source is missing", async () => {
  const { wide } = await show({ counted: null, balance: "-4300.00" });
  expect(wide.queryByText(/Unknown/)).toBeNull();
  expect(wide.getByText("Still without a source").nextElementSibling?.textContent).toBe("₹4,300");
});

it("lists an entry without a date first and shows how each is known when pressed", async () => {
  const { list, onNavigate } = await show();
  const [gift, coins] = list.getAllByRole("listitem");
  expect(gift.textContent).toMatch(/Gift.*No date.*Your word.*Paid in cash not confirmed.*₹300.*—/);
  fireEvent.click(within(gift).getByRole("button"));
  expect(gift.textContent).toContain("Not confirmed. Maybe by card.");
  fireEvent.click(within(coins).getByRole("button"));
  expect(coins.textContent).toMatch(/Record in the app.*Less₹250, Paid by card/);
  fireEvent.click(within(coins).getByRole("button", { name: /Open the investment/ }));
  expect(onNavigate).toHaveBeenCalledWith("holdings", { instrumentId: 7 });
});

it("narrows the list to a pressed stream, and back", async () => {
  const { wide, list } = await show();
  const coins = wide.getByRole("button", { name: "Cash out, Coins: show in the list" });
  fireEvent.click(coins);
  expect(coins.getAttribute("aria-pressed")).toBe("true");
  expect(list.queryByText("Wages")).toBeNull();
  fireEvent.click(list.getByRole("button", { name: "Show all" }));
  expect(list.getByText("Wages")).toBeTruthy();
});

it("asks for one person, and says that the jar is everyone's", async () => {
  const { picture } = await show({}, false, "id-Asha");
  expect(asked).toEqual(["/api/cash-jar?period=all&pan_id=id-Asha"]);
  expect(picture.textContent).toContain("The jar itself is for everyone and all years.");
  expect(picture.textContent).toContain("To sort out · everyone, all years");
});

it("counts a bank withdrawal, leaves one aside with a reason, or takes that back", async () => {
  const { list } = await show();
  const rows = within(screen.getByRole("region", { name: "Cash at the bank to sort out" }));
  fireEvent.click(rows.getByRole("button", { name: "Count as cash in" }));
  await waitFor(() => expect(asked).toHaveLength(2));
  await waitFor(() => expect(rows.getByRole("button", { name: "Don't track" }).hasAttribute("disabled")).toBe(false));
  fireEvent.click(rows.getByRole("button", { name: "Don't track" }));
  fireEvent.change(rows.getByLabelText(/Why it isn't tracked/), { target: { value: "Handed on" } });
  fireEvent.click(rows.getByRole("button", { name: "Don't track" }));
  await waitFor(() => expect(asked).toHaveLength(3));
  fireEvent.click(list.getByText("Not tracked in cash: 1 bank payment"));
  fireEvent.click(list.getByRole("button", { name: /Handed on/, hidden: true }));
  fireEvent.click(list.getByRole("button", { name: "Take it out of here", hidden: true }));
  await waitFor(() => expect(sent).toHaveLength(3));
  expect(sent).toEqual([
    { txn_id: 5, put: "jar", note: "" }, { txn_id: 5, put: "not_tracked", note: "Handed on" }, { txn_id: 9, put: null, note: "" },
  ]);
});

it("says that small withdrawals are assumed to be spent, and hides amounts in privacy mode", async () => {
  const { list } = await show();
  expect(list.getByText(/Daily spending, assumed: 2 small withdrawals/).textContent).toContain("₹14,000");
  cleanup();
  await show({ unconfirmed: "300.00", missing_without_unconfirmed: "4000.00" }, true);
  expect(document.body.textContent).not.toMatch(/₹[\d]|1111/);
});
