import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { openPart } from "../testParts";
import { afterEach, describe, expect, it, vi } from "vitest";
import { YEAR } from "../testRange";
import { BankPage } from "./BankPage";

const account = {
  id: 1, bank: "HDFC Bank", last4: "1111", owner_id: "p1", owner_label: "Asha",
  loops: [
    {
      start: "2025-04-01", end: "2025-06-30", opening: "10.00", money_in: "90000.00",
      money_out: "6500.00", closing: "83510.00", closes: true, difference: "0.00",
    },
  ],
  gaps: [{ start: "2025-07-01", end: "2025-08-31", latest: true }],
  statements: [{ file_id: "bank-1", file_name: "asha.xlsx", start: "2025-04-01", end: "2025-06-30" }],
};
const overview = (more: object = {}) => ({
  owners: [
    { id: "p1", label: "Asha", kind: "person", has_account: true },
    { id: "p2", label: "Ravi", kind: "person", has_account: false },
  ],
  accounts: [account],
  years: ["2025-26"],
  categories: [
    { key: "food", label: "Food & groceries", direction: "out" },
    { key: "salary", label: "Salary", direction: "in" },
    { key: "investments", label: "Investments", direction: "out" },
    { key: "travel", label: "Travel", direction: "out" },
    { key: "needs_review", label: "Needs a category", direction: "both" },
  ],
  small_amount_limit: "1000.00",
  period: { start: "2025-04-01", end: "2025-04-30", missing: [] },
  totals: {
    income: "90000.00", spending: "4500.00", left_over: "85500.00", sold: "0.00", invested: "3000.00", property_paid: "0.00", insurance_in: "0.00", borrowed: "0.00", repaid: "0.00",
    money_in: "90000.00", money_out: "7500.00", family_in: "0.00", family_out: "2000.00",
    family_net: "-2000.00", reversed_in: "0.00", reversed_out: "0.00", balance_change: "80500.00", count: 4,
  },
  comparison: {
    start: "2025-04-01", end: "2025-04-30", before_start: "2025-03-01", before_end: "2025-03-31",
    income_change: "0.00", spending_change: "-600.00", left_out: [],
  },
  by_category: [
    { category: "salary", direction: "in", group: "income", amount: "90000.00", count: 1, share: "100.0", change: "0.00" },
    { category: "needs_review", direction: "out", group: "spending", amount: "4500.00", count: 1, share: "100.0", change: "-600.00" },
    { category: "investments", direction: "out", group: "investments", amount: "3000.00", count: 1, share: null, change: "3000.00" },
  ],
  friends: ["Meera Iyer"],
  loans_to_confirm: 0,
  family: [],
  review_count: 2,
  ...more,
});
const ABOUT = { note: null, written_on: null, suggestion: null, friend: null, friend_said: false, asks_friend: false };
const ROW = {
  id: 5, day: "2025-04-03", account_id: 1, owner_label: "Asha", payee: "KIRAN RAO",
  narration: "UPI-KIRAN RAO-••0001", direction: "out", amount: "4500.00", balance: "10.00",
  category: "needs_review", source: "auto", reason: "Not recognised", has_payee: true,
  payee_count: 3, matched: null, about: ABOUT, parts: [], can_split: true,
};
const EXPLAINED = {
  day: "2025-05-06", direction: "out", amount: "5000.00", owner_label: "Asha",
  account: "HDFC Bank ••1111", payee: "FUND HOUSE", method: "NEFT",
  narration: "NEFT-FUND HOUSE-500000000042", reference: "500000000042", explained: true,
  title: "Paid for this investment", detail: "Paid from FUND HOUSE.",
  paid_for: [
    { name: "Sample Flexi Cap Fund", day: "2025-05-06", amount: "5000.00", units: "10", usd: null, instrument_id: 4 },
  ],
  todo: [],
  source: { file_name: "bank.xlsx", period_from: "2025-04-01", period_to: "2026-03-31", row: 7, file_id: "txn-5" },
  transaction: ROW, share: null,
};
const TYPED = [{ text: "…HOUSE-", hit: false }, { text: "500000000042", hit: true }];
const PAYMENT = { how: "exact", matched_text: TYPED, ...EXPLAINED };
const FOUND = {
  results: [
    PAYMENT,
    {
      how: "exact", matched_text: [], share: null, day: "2025-05-07", direction: "out", amount: "700.00", owner_label: "Ravi",
      account: "Mutual funds", payee: "Sample Debt Fund", method: null, narration: null, reference: null,
      explained: false, title: "No bank payment is matched with this record", detail: "",
      paid_for: [], todo: [{ action: "statement", text: "Missing: Ravi's bank statement." }],
      source: null, transaction: null,
    },
  ],
  total: 2, elsewhere: 0, bank_rows: 1, amount_in: "0.00", amount_out: "5000.00", same_payee: null,
};
const ONE = { ...FOUND, results: [PAYMENT], total: 1 };
/** Three equal payments, and nothing to tell which paid for which of three investments. */
const THREE = {
  ...FOUND, total: 3, bank_rows: 3, amount_out: "15000.00",
  results: [7, 8, 9].map((id) => ({
    ...PAYMENT, title: "Paid for one of these 3 investments", transaction: { ...ROW, id },
    share: { id: "7", payments: 3, amount: "15000.00", investments: 3, one_of: true },
    paid_for: ["A", "B", "C"].map((n) => ({ ...EXPLAINED.paid_for[0], name: `Sample Fund ${n}` })),
  })),
};
const REVIEW = {
  count: 2, amount: "7000.00", group_count: 1,
  groups: [
    {
      payee: "KIRAN RAO", has_payee: true, direction: "out", amount: "7000.00",
      payments: [
        { id: 6, day: "2025-04-09", account_id: 1, amount: "2000.00", narration: "UPI-KIRAN RAO", about: ABOUT },
        { id: 5, day: "2025-04-03", account_id: 1, amount: "5000.00", narration: "UPI-KIRAN RAO-DINNER", about: ABOUT },
      ],
      also: [{ category: "food", count: 1 }],
      suggestion: { category: "food", why: "The note on a payment says “dinner”." },
    },
  ],
};
const MONTHS = {
  range: { ...YEAR, start: "2025-04-01", data_from: "2025-04-01" },
  months: [
    { month: "2025-04", income: "90000.00", spending: "4500.00", missing: [] },
    { month: "2025-05", income: null, spending: null, missing: ["HDFC Bank ••1111"] },
  ],
};
const ANSWERS: Record<string, object> = {
  "/api/bank/months": MONTHS,
  "/api/bank/balance-trends": {
    range: YEAR,
    trends: { "1": [{ as_of: "2025-04-01", value: "10.00" }, { as_of: "2025-06-30", value: "83510.00" }] },
  },
  "/api/bank/overview": overview(),
  "/api/bank/review": REVIEW,
  "/api/bank/reconcile": { total: { to_look_at: 3 } },
  "/api/bank/transactions/": EXPLAINED,
  "/api/bank/transactions?": { rows: [ROW], total: 1, amount_in: "0.00", amount_out: "4500.00" },
  "/api/bank/decisions": { changed: 2, undo: "token-1" },
  "/api/bank/notes": { changed: 1, undo: "token-3" },
  "/api/bank/splits": { changed: 1, undo: "token-4" },
  "/api/bank/undo": { changed: 1, undo: null },
  "/api/bank/find": FOUND,
};
function serve(more: Record<string, object> = {}) {
  const mock = vi.fn((url: RequestInfo | URL, _init?: RequestInit) => {
    const found = Object.entries({ ...ANSWERS, ...more }).find(([part]) => String(url).startsWith(part));
    return Promise.resolve(new Response(JSON.stringify(found?.[1] ?? {}), { status: found ? 200 : 404 }));
  });
  vi.stubGlobal("fetch", mock);
  return mock;
}
const sent = (mock: ReturnType<typeof serve>, url: string) =>
  mock.mock.calls.filter(([u]) => String(u) === url).map(([, init]) => JSON.parse(String(init?.body)));

const find = async (text: string) =>
  fireEvent.change(await screen.findByLabelText("Find a transaction", { selector: "input" }), { target: { value: text } });
const openTab = async (name: string) => {
  await screen.findByRole("navigation", { name: "Parts of Bank" });
  openPart(name);
};

const page = (privacy = false, more: object = {}) => (
  <BankPage
    privacy={privacy}
    themeKey="t"
    owner=""
    onOpenReconcile={() => undefined}
    onOpenHolding={() => undefined}
    {...more}
  />
);
const show = (privacy = false, more: object = {}) => render(page(privacy, more));

/** Everything a person or a screen reader can get at. */
const said = (container: HTMLElement) =>
  [
    container.textContent,
    ...[...container.querySelectorAll("*")].flatMap((el) => ["aria-label", "title"].map((a) => el.getAttribute(a))),
  ].join("\n");

afterEach(() => {
  localStorage.clear();
  cleanup();
  vi.unstubAllGlobals();
});

describe("Rent for tax", () => {
  const rent = {
    is_rent: false, source: null, payer_id: "p1", payer_label: "Asha", receiver_id: "p2", receiver_label: "Ravi",
  };
  const family = (more: object) => {
    const row = { ...ROW, category: "family_transfer", family_rent: { ...rent, ...more } };
    return {
      "/api/bank/overview": overview({ categories: [{ key: "family_transfer", label: "Family transfer", direction: "both" }] }),
      "/api/bank/transactions/": { ...EXPLAINED, transaction: row },
      "/api/bank/transactions?": { rows: [row], total: 1, amount_in: "0.00", amount_out: "4500.00" },
      "/api/bank/family-rent": { changed: 3, undo: "token-2" },
    };
  };
  const open = async () => {
    await openTab("Transactions");
    fireEvent.click(await screen.findByRole("button", { name: /KIRAN RAO/ }));
  };

  it("says that a family transfer is rent for tax, and why", async () => {
    serve(family({ is_rent: true, source: "rule" }));
    show();
    await open();
    expect(screen.getByRole("button", { name: /KIRAN RAO/ }).textContent).toContain("Family transfer · rent for tax");
    expect(await screen.findByText(/your rule/)).toBeTruthy();
    expect(screen.getByRole("button", { name: "Not rent" })).toBeTruthy();
  });

  it("marks one payment, or saves a rule for one amount from a day on", async () => {
    const mock = serve(family({}));
    show();
    await open();
    fireEvent.click(await screen.findByRole("button", { name: "Rent for tax" }));
    await waitFor(() => expect(sent(mock, "/api/bank/family-rent")).toEqual([{ txn_id: 5, is_rent: true }]));
    fireEvent.click(await screen.findByRole("button", { name: "Every payment from Asha to Ravi" }));
    fireEvent.change(screen.getByLabelText("From", { selector: "input" }), { target: { value: "2025-04-01" } });
    fireEvent.change(screen.getByLabelText(/Only this amount/), { target: { value: "4,500" } });
    fireEvent.click(screen.getByRole("button", { name: "Save rule" }));
    expect(await screen.findByText("Rule saved. It fits 3 payments so far.")).toBeTruthy();
    expect(sent(mock, "/api/bank/family-rent/rules")).toEqual([
      { payer_id: "p1", receiver_id: "p2", start: "2025-04-01", end: null, amount: "4500" },
    ]);
  });
});

describe("BankPage", () => {
  it("shows the totals, what they leave out and how they changed", async () => {
    const mock = serve();
    show();
    const totals = await screen.findByRole("region", { name: "Totals" });
    expect(within(totals).getByText("₹85,500")).toBeTruthy();
    expect(totals.textContent).toContain("₹600 less than 1 Mar 2025 to 31 Mar 2025");
    expect(totals.textContent).toContain("Put into investments₹3,000");
    expect(totals.textContent).toContain("Family transfers₹2,000 out, ₹0 in");
    expect(totals.textContent).toContain("Change in bank balances, with these₹80,500");
    expect(mock.mock.calls.map((call) => String(call[0]))).toContain("/api/bank/overview?period=latest");
  });

  it("says why there is no change to show", async () => {
    serve({ "/api/bank/overview": overview({ comparison: null }) });
    show();
    expect(await screen.findByText(/^Change: —/)).toBeTruthy();
  });

  it("opens a category's transactions, and a month from its bar", async () => {
    const mock = serve();
    show();
    fireEvent.click(await screen.findByRole("button", { name: /^May 2025/ }));
    await waitFor(() => expect(String(mock.mock.calls.at(-1)![0])).toBe("/api/bank/overview?period=month%3A2025-05"));
    fireEvent.click(await screen.findByRole("button", { name: "Salary" }));
    await screen.findByText("KIRAN RAO");
    const url = String(mock.mock.calls.find(([u]) => String(u).includes("transactions?"))![0]);
    expect(url).toContain("category=salary&direction=in");
    expect(url).toContain("period=month%3A2025-05");
  });

  it("has a card per account that opens its transactions", async () => {
    const mock = serve();
    show();
    await openTab("Accounts");
    const card = await screen.findByRole("group", { name: "Asha, HDFC Bank ••1111" });
    expect(card.textContent).toContain("₹83,510");
    expect(card.textContent).toContain("Balance on 30 Jun 2025");
    expect(card.textContent).toContain("Download from HDFC Bank");
    expect(await within(card).findByRole("img", { name: /balance, 28 Dec 2025 to/ })).toBeTruthy();
    fireEvent.click(within(card).getByRole("button", { name: /^Transactions/ }));
    await screen.findByText("KIRAN RAO");
    const url = String(mock.mock.calls.find(([u]) => String(u).includes("transactions?"))![0]);
    expect(url).toContain("period=all");
    expect(url).toContain("account_id=1");
  });

  it("shows only the chosen person's accounts", async () => {
    serve();
    show(false, { owner: "p2" });
    await screen.findByText("Where the money went");
    expect(screen.queryByRole("group", { name: /Asha/ })).toBeNull();
  });

  it("lists what is left to do, and where", async () => {
    serve();
    const onOpenReconcile = vi.fn();
    show(false, { onOpenReconcile });
    expect(await screen.findByText("3 things don't match between your bank and investments")).toBeTruthy();
    expect(screen.getByText("2 payments have no category")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /See them/ }));
    expect(onOpenReconcile).toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: /Choose categories/ }));
    expect(await screen.findByText(/dinner/)).toBeTruthy();
    await openTab("Where it went");
    fireEvent.click(screen.getByRole("button", { name: /See which/ }));
    expect(await screen.findByText("Balances add up")).toBeTruthy();
  });

  it("gives the months as a table, with — where a month isn't known", async () => {
    serve();
    show();
    fireEvent.click(await screen.findByRole("button", { name: /^Show as table/ }));
    const rows = within(screen.getByRole("table", { name: "Money in and out by month" })).getAllByRole("row");
    expect(rows.slice(1).map((r) => r.textContent)).toEqual(["May 2025*——", "Apr 2025₹90,000₹4,500"]);
  });

  it("files a payee's payments with one press and can take it back", async () => {
    const mock = serve();
    show();
    await openTab("Needs a category");
    expect(await screen.findByText(/dinner/)).toBeTruthy();
    expect(screen.getByText("Also changes 1 other payment, now Food & groceries")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Use it" }));
    fireEvent.click(await screen.findByRole("button", { name: "Undo" }));
    expect(await screen.findByText("Undone.")).toBeTruthy();
    expect(sent(mock, "/api/bank/decisions")).toEqual([{ txn_ids: [6, 5], category: "food", always: false }]);
    expect(sent(mock, "/api/bank/undo")).toEqual([{ token: "token-1" }]);
  });

  it("opens a payment in the list with its reason and its row in the file", async () => {
    serve();
    show();
    await openTab("Transactions");
    fireEvent.click(await screen.findByRole("button", { name: /KIRAN RAO/ }));
    expect(await screen.findByText("Paid for this investment")).toBeTruthy();
    expect(screen.getByText(/bank\.xlsx, row 7/)).toBeTruthy();
  });

  describe("a note on a payment", () => {
    const noted = (about: object, more: object = {}) => {
      const row = { ...ROW, ...more, about: { ...ABOUT, ...about } };
      return {
        "/api/bank/transactions/": { ...EXPLAINED, transaction: row },
        "/api/bank/transactions?": { rows: [row], total: 1, amount_in: "0.00", amount_out: "4500.00" },
      };
    };
    const written = { note: "Goa trip, booked by Ravi", written_on: "2026-07-03", suggestion: { category: "travel", label: "Travel", why: "Your note says “trip”." } };
    const open = async () => {
      await openTab("Transactions");
      fireEvent.click(await screen.findByRole("button", { name: /^KIRAN RAO/ }));
    };

    it("is added where the payment is shown", async () => {
      const mock = serve();
      show();
      await open();
      fireEvent.click(await screen.findByRole("button", { name: "Add a note: FUND HOUSE" }));
      expect(screen.getByRole<HTMLButtonElement>("button", { name: "Save" }).disabled).toBe(true);
      expect(screen.queryByLabelText("Lent to")).toBeNull();
      fireEvent.change(screen.getByLabelText("Note"), { target: { value: "Goa trip" } });
      fireEvent.click(screen.getByRole("button", { name: "Save" }));
      expect(await screen.findByText("Note saved.")).toBeTruthy();
      expect(sent(mock, "/api/bank/notes")).toEqual([{ txn_id: 5, note: "Goa trip", friend: null }]);
      expect(screen.getByRole("button", { name: "Undo" })).toBeTruthy();
    });

    it("shows its day, and files nothing until its suggestion is taken", async () => {
      const mock = serve(noted(written));
      show();
      await openTab("Transactions");
      expect((await screen.findByRole("button", { name: /^KIRAN RAO/ })).textContent).toContain("Note: Goa trip, booked by Ravi");
      await open();
      expect((await screen.findByText(/^Note, 3 Jul 2026/)).closest("p")!.textContent).toBe("Note, 3 Jul 2026: Goa trip, booked by Ravi");
      expect(sent(mock, "/api/bank/decisions")).toEqual([]);
      fireEvent.click(screen.getByRole("button", { name: "Use it: Travel for FUND HOUSE" }));
      await waitFor(() => expect(sent(mock, "/api/bank/decisions")).toEqual([{ txn_ids: [5], category: "travel", always: false }]));
    });

    it("asks in the same form whose loan it was", async () => {
      const mock = serve(noted({ asks_friend: true, friend: "KIRAN RAO" }, { category: "lent" }));
      show();
      await open();
      fireEvent.click(await screen.findByRole("button", { name: "Add a note, or change who it was for: FUND HOUSE" }));
      const form = screen.getByRole("form", { name: "Note on FUND HOUSE" });
      expect(form.textContent).toContain("The bank says KIRAN RAO.");
      fireEvent.change(within(form).getByLabelText("Lent to"), { target: { value: "Meera Iyer" } });
      fireEvent.click(within(form).getByRole("button", { name: "Save" }));
      await waitFor(() => expect(sent(mock, "/api/bank/notes")).toEqual([{ txn_id: 5, note: "", friend: "Meera Iyer" }]));
    });

    it("is hidden in privacy mode", async () => {
      serve(noted(written));
      const { container } = show(true);
      await openTab("Transactions");
      fireEvent.click(await screen.findByRole("button", { name: /^Name hidden/ }));
      expect((await screen.findByText("Note:")).closest("p")!.textContent).toBe("Note: Hidden in privacy mode");
      expect(said(container)).not.toMatch(/Goa|trip/);
    });
  });

  describe("a split payment", () => {
    const choose = async (part: number, option: string) => {
      fireEvent.click(screen.getByRole("combobox", { name: `Category of part ${part}` }));
      const found = await screen.findByRole("option", { name: option });
      fireEvent.pointerDown(found);
      fireEvent.click(found);
    };
    const amount = (part: number) => screen.getByLabelText<HTMLInputElement>(`Amount of part ${part}`);
    const save = () => screen.getByRole<HTMLButtonElement>("button", { name: "Save split" });

    it("starts with two parts, the last one taking what is left", async () => {
      const mock = serve();
      show();
      await openTab("Transactions");
      fireEvent.click(await screen.findByRole("button", { name: /^KIRAN RAO/ }));
      fireEvent.click(await screen.findByRole("button", { name: "Split: FUND HOUSE" }));
      expect(amount(2).value).toBe("4500.00");
      fireEvent.change(amount(1), { target: { value: "1,499.90" } });
      expect(amount(2).value).toBe("3000.10");
      expect(save().disabled).toBe(true);
      await choose(1, "Food & groceries");
      await choose(2, "Travel");
      fireEvent.change(screen.getByLabelText("Note on part 2"), { target: { value: "Cab" } });
      // Typed by hand, the parts must still add up.
      fireEvent.change(amount(2), { target: { value: "3000" } });
      expect(screen.getByRole("form").textContent).toContain("₹0.10 left");
      expect(save().disabled).toBe(true);
      fireEvent.change(amount(2), { target: { value: "3000.10" } });
      fireEvent.click(save());
      await waitFor(() =>
        expect(sent(mock, "/api/bank/splits")).toEqual([
          {
            txn_id: 5,
            parts: [{ category: "food", amount: "1499.90", note: "" }, { category: "travel", amount: "3000.10", note: "Cab" }],
          },
        ])
      );
      expect(await screen.findByText("Split into 2 parts.")).toBeTruthy();
    });

    it("names its parts in a search result too", async () => {
      const parts = [
        { category: "food", label: "Food & groceries", amount: "1499.90", note: "" },
        { category: "travel", label: "Travel", amount: "3000.10", note: "" },
      ];
      serve({ "/api/bank/find": { ...ONE, results: [{ ...PAYMENT, title: "Split into 2 parts", transaction: { ...ROW, category: "split", parts } }] } });
      show();
      await find("4500");
      expect((await screen.findAllByText("Split: Food & groceries + Travel")).length).toBeGreaterThan(0);
    });

    it("says so in its row, opens to its parts and can be one again", async () => {
      const row = {
        ...ROW, category: "split", source: "user",
        parts: [
          { category: "food", label: "Food & groceries", amount: "1499.90", note: "" },
          { category: "travel", label: "Travel", amount: "3000.10", note: "Cab" },
        ],
      };
      const mock = serve({
        "/api/bank/transactions/": { ...EXPLAINED, title: "Split into 2 parts", detail: "Names and amounts.", transaction: row },
        "/api/bank/transactions?": { ...(ANSWERS["/api/bank/transactions?"] as object), rows: [row] },
      });
      show();
      await openTab("Transactions");
      const line = await screen.findByRole("button", { name: /^KIRAN RAO/ });
      expect(line.textContent).toContain("Split: Food & groceries + Travel");
      fireEvent.click(line);
      const parts = await screen.findByRole("list", { name: "Parts of FUND HOUSE" });
      expect(within(parts).getAllByRole("listitem").map((li) => li.textContent)).toEqual(["Food & groceries₹1,499.90", "TravelCab₹3,000.10"]);
      expect(screen.queryByText("Names and amounts.")).toBeNull();
      expect(screen.queryByRole("combobox", { name: /^Change category/ })).toBeNull();
      fireEvent.click(screen.getByRole("button", { name: "Remove split: FUND HOUSE" }));
      await waitFor(() => expect(sent(mock, "/api/bank/splits")).toEqual([{ txn_id: 5, parts: [] }]));
    });
  });

  it("says which months an account is missing", async () => {
    serve();
    show();
    await openTab("Accounts");
    expect(await screen.findByText("1 Jul 2025 to 31 Aug 2025, the newest months")).toBeTruthy();
    expect(screen.getByText("Balances add up")).toBeTruthy();
  });

  it("points to Loans for what may be a loan to a friend", async () => {
    serve({ "/api/bank/overview": overview({ loans_to_confirm: 2 }) });
    show();
    expect(await screen.findByText("2 payees may be a loan to a friend")).toBeTruthy();
    expect(screen.getByRole("link", { name: "See on Loans →" }).getAttribute("href")).toBe("#loans");
  });

  it("says where to add statements when there are none", async () => {
    serve({ "/api/bank/overview": overview({ accounts: [] }) });
    show();
    expect(await screen.findByText("No bank statements yet")).toBeTruthy();
    expect(screen.getByRole("link", { name: /Open Import & export/ }).getAttribute("href")).toBe("#files?tab=bank");
  });

  it("hides amounts, names, references and account digits in privacy mode", async () => {
    serve();
    const { container } = show(true);
    const seen = [said(container)];
    await openTab("Needs a category");
    await screen.findByText("Use it");
    fireEvent.click(screen.getByRole("button", { name: "2 payments, show" }));
    seen.push(said(container));
    await openTab("Family transfers");
    seen.push(said(container));
    await openTab("Transactions");
    fireEvent.click(await screen.findByRole("button", { name: /Name hidden/ }));
    await screen.findByText("Paid for this investment");
    seen.push(said(container));
    await openTab("Accounts");
    await screen.findByText("Balances add up");
    seen.push(said(container));
    await find("fund house");
    fireEvent.click(await screen.findByRole("button", { name: /Name hidden.*Money out/ }));
    seen.push(said(container));
    for (const text of seen) {
      expect(text).not.toMatch(/₹\d|KIRAN|FUND HOUSE|dinner|1111|5000000000|\.xlsx/);
    }
  });

  it("follows the person chosen in the header and never shows another's figures meanwhile", async () => {
    const mock = serve();
    const { rerender } = show();
    await screen.findByText("Where the money went");
    rerender(page(false, { owner: "huf:sample" }));
    expect(screen.queryByText("Where the money went")).toBeNull();
    await screen.findByText("Where the money went");
    expect(mock.mock.calls.some(([u]) => String(u).includes("overview?period=latest&owner=huf%3Asample"))).toBe(true);
  });

  it("says when the server fails, with a way to try again", async () => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(new Response("{}", { status: 500 }))));
    show();
    expect(await screen.findByText("Bank transactions couldn't be loaded")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Try again" })).toBeTruthy();
  });

  it("opens the only result, says why and where from, and keeps the text out of the URL", async () => {
    const mock = serve({ "/api/bank/find": ONE });
    const onOpenHolding = vi.fn();
    show(false, { onOpenHolding });
    await find("500000000042");
    expect((await screen.findAllByText("Paid for this investment")).length).toBeGreaterThan(0);
    expect(screen.getByText("500000000042", { selector: "mark" })).toBeTruthy();
    expect(screen.getByText(/bank\.xlsx, row 7/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /Open holding/ }));
    expect(onOpenHolding).toHaveBeenCalledWith(4);
    expect(mock.mock.calls.some(([u]) => String(u).includes("500000000042"))).toBe(false);
  });

  it("lists several results closed, with a record's missing statement one press away", async () => {
    serve();
    show();
    await find("sample");
    const rows = await screen.findAllByRole("button", { expanded: false, name: /Money out/ });
    expect(rows.length).toBe(2);
    expect(screen.queryByText("Where this came from")).toBeNull();
    fireEvent.keyDown(rows[0], { key: "ArrowDown" });
    rows[0].focus();
    fireEvent.keyDown(rows[0], { key: "ArrowDown" });
    expect(document.activeElement).toBe(rows[1]);
    fireEvent.click(rows[1]);
    expect(screen.getByText("Missing: Ravi's bank statement.")).toBeTruthy();
    expect(screen.getByRole("link", { name: /Open Import & export/ }).getAttribute("href")).toBe("#files?tab=bank");
  });

  it("shows equal payments as one line each and their investments once", async () => {
    serve({ "/api/bank/find": THREE });
    const { container } = show();
    await find("fund house");
    const group = await screen.findByRole("button", { name: /3 payments, ₹15,000\.00 in total, paid for 3 investments/ });
    const rows = screen.getAllByRole("button", { name: /Money out/ });
    expect(rows.length).toBe(3);
    expect(screen.queryByText("Sample Fund A")).toBeNull();
    fireEvent.click(group);
    rows.forEach((row) => fireEvent.click(row));
    expect(screen.getAllByText(/^Sample Fund [ABC]$/).length).toBe(3);
    expect(container.textContent).toContain("3 bank rows · Out ₹15,000.00");
  });

  it("files all the rows of one payee from the results", async () => {
    const same_payee = { payee: "KIRAN RAO", direction: "out", txn_ids: [7, 8] };
    serve({ "/api/bank/find": { ...FOUND, same_payee } });
    show();
    await find("kiran");
    expect(await screen.findByText(/File all 2 payments to/)).toBeTruthy();
    expect(screen.getByRole("combobox", { name: "Category for all of these" })).toBeTruthy();
  });

  it("says who was searched and offers the others when nothing is found", async () => {
    const none = { ...FOUND, results: [], total: 0, bank_rows: 0, elsewhere: 3 };
    const mock = serve({ "/api/bank/find": none });
    show(false, { owner: "p1", findText: "sample 700" });
    expect(await screen.findByText(/Nothing found, for Asha/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Show" }));
    expect(await screen.findByText(/for everyone/)).toBeTruthy();
    expect(sent(mock, "/api/bank/find").map((b) => b.owner)).toEqual(["p1", null]);
  });
});
