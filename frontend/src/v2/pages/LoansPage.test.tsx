import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { openPart } from "../testParts";
import { afterEach, describe, expect, it, vi } from "vitest";
import { PropertyDetail } from "../components/loans/PropertyDetail";
import { forgetAnswers } from "../lib/answers";
import { LoansPage } from "./LoansPage";

const loan = {
  id: 1, name: "Home loan from Sample Bank", purpose: null, lender: "Sample Bank", lender_id: null, kind: "home",
  amount: "500000.00", start_date: "2026-06-10",
  borrowers: [{ pan_id: "p1", label: "Asha", share: "60" }, { pan_id: "p2", label: "Ravi", share: "40" }],
  co_borrowers: [], rates: [], monthly_rest: false, repayment: null,
  rate: null, term_months: null, emi: "4500.00", ends_on: null, property_id: 7, note: "", closed: false, closed_on: null, paid_in_all: null, paid_in_all_from: null, paid_in_all_complete: false,
  interest_paid: null, start_about: null, store: null, price: null, down_payment: null, down_payment_certain: true, all_payments: false, balances: [],
  owed: "500000.00", owed_here: "500000.00", lent_here: false, in_family: false, owed_as_of: "2026-06-10",
  how: "borrowed", estimated: true, explanation: "EMIs paid aren't taken off.",
  paid_pct: "1.8", paid: "9000.00", paid_count: 2, said_count: 0, received: null, received_count: 0, last_paid_on: "2026-08-10",
};
const details = {
  price: "1000000.00", owners: loan.borrowers, paid: "1000000.00", costs_total: "70000.00",
  parts: [
    { day: "2026-06-01", amount: "50000.00", paid_by: "Kiran Rao", in_family: false },
    { day: "2026-06-10", amount: "950000.00", paid_by: "Asha", in_family: true },
  ],
  costs: [{ kind: "Stamp duty", day: null, amount: "70000.00", paid_by: "Ravi", in_family: true }],
};
const answer = (more: object = {}) => ({
  from_bank: [], friends: [], unnamed: [],
  as_of: "2026-12-20", total_assets: "1000000.00", loans_total: { owed: "500000.00", lent: "0.00" },
  net_worth: "500000.00", loans: [loan], people: [{ pan_id: "p1", label: "Asha" }, { pan_id: "p2", label: "Ravi" }],
  properties: [
    { instrument_id: 7, name: "Sample Flat", value: "1000000.00", value_date: "2026-06-10", at_purchase_price: true, owed: "500000.00", equity: "500000.00", details },
  ],
  ...more,
});
const onChanged = vi.fn();
const show = (body: object, props: { privacy?: boolean; panId?: string; home?: number } = {}) => {
  const get = vi.fn(async (_url: string, _init?: RequestInit) => new Response(JSON.stringify(body), { headers: { "Content-Type": "application/json" } }));
  vi.stubGlobal("fetch", get);
  render(
    props.home
      ? <PropertyDetail instrumentId={props.home} panId="" privacy={false} onChanged={onChanged} />
      : <LoansPage privacy={props.privacy ?? false} panId={props.panId ?? ""} onChanged={onChanged} />
  );
  return get;
};

afterEach(() => {
  localStorage.clear();
  cleanup();
  onChanged.mockClear();
  vi.unstubAllGlobals();
});

describe("LoansPage", () => {
  it("shows a loan without its house, and says once why the amount is an estimate", async () => {
    show(answer());
    const card = await screen.findByRole("group", { name: "Home loan, Sample Bank" });
    expect(card.textContent).toContain("Asha 60%, Ravi 40%");
    expect(card.textContent).toContain("Paid, 2 payments");
    expect(card.textContent).toContain("For Sample Flat");
    expect(screen.queryByRole("group", { name: "Sample Flat" })).toBeNull();
    expect(document.body.textContent).not.toMatch(/equity|Add a property/i);
    const [mark, ...others] = within(card).getAllByRole("button", { name: /estimated/i });
    expect(others).toEqual([]);
    fireEvent.click(mark);
    await screen.findByText("EMIs paid aren't taken off.");
    expect(screen.getByRole("group", { name: "Net worth" }).textContent).toContain("5,00,000");
  });

  it("shows a house with its loans in its holding, and nothing for another asset", async () => {
    show(answer(), { home: 7 });
    const flat = await screen.findByRole("group", { name: "Sample Flat" });
    expect(flat.textContent).toContain("Price paid · 10 Jun");
    expect(flat.textContent).toContain("Home equity");
    expect(flat.textContent).toContain("Paid for with Home loan, Sample Bank");
    expect(flat.querySelector("details")!.open).toBe(false);
    expect(flat.querySelector("details")!.textContent).toMatch(/Kiran Rao · 1 Jun.*Stamp duty · Ravi/);
    cleanup();
    const get = show(answer(), { home: 8 });
    await waitFor(() => expect(get).toHaveBeenCalled());
    expect(screen.queryByRole("group")).toBeNull();
  });

  it("shows a loan whose terms aren't known, without a zero or a guess", async () => {
    show(answer({
      loans_total: null,
      loans: [{
        ...loan, kind: "car", property_id: null, amount: null, emi: null, owed: null, owed_here: null, owed_as_of: null,
        how: "unknown", estimated: false, explanation: "Not known.", paid_pct: null,
      }],
    }));
    const card = await screen.findByRole("group", { name: "Car loan, Sample Bank" });
    expect(card.textContent).toContain("Not counted in net worth yet");
    expect(card.textContent).toContain("9,000");
    expect(card.textContent).toMatch(/Still owed—/);
    expect(card.textContent).not.toMatch(/₹0/);
    fireEvent.click(within(card).getByRole("button", { name: "Add the loan statement" }));
    const form = await screen.findByRole("dialog", { name: "Edit loan" });
    expect((within(form).getByLabelText(/Amount borrowed/) as HTMLInputElement).value).toBe("");
  });

  it("shows loans only the bank knows, and friends", async () => {
    const one = { name: "Sample Lender", owner_label: "Asha", borrowed: "50000.00", repaid: "50000.00", settled: true, paid_pct: "100.0", repaid_count: 1, first_day: "2026-06-01", last_day: "2026-06-05" };
    show(answer({
      loans: [], loans_total: null,
      from_bank: [one, { ...one, name: "Old Bank", borrowed: null, settled: false, paid_pct: null }],
      friends: [{ name: "Kiran Rao", lent: "15000.00", returned: "9000.00", returned_pct: "60.0", open_balance: "6000.00", settled: false, last_day: "2026-07-01", confirmed: true, why: "", txn_id: 9, id: "f1", returned_bank: "9000.00", returned_cash: "0.00", cash: [], cash_pct: "0.0" }],
    }));
    expect((await screen.findByRole("group", { name: "Sample Lender" })).textContent).toMatch(/Paid back.*Still owed₹0/);
    expect(screen.getByRole("group", { name: "Old Bank" }).textContent).toMatch(/Still owed—Borrowed —/);
    // One part at a time, under figures that stay.
    expect(screen.queryByRole("heading", { name: "Lent to friends" })).toBeNull();
    openPart("Lent to friends");
    expect(screen.queryByRole("group", { name: "Sample Lender" })).toBeNull();
    expect(screen.getByRole("heading", { name: "Lent to friends" }).closest("section")!.textContent).toMatch(/Kiran Rao.*They owe you₹6,000/);
    expect(screen.queryByRole("heading", { name: "No loans" })).toBeNull();
  });

  const toFriends = async () => {
    await screen.findByRole("navigation", { name: "Parts of Loans" });
    openPart("Lent to friends");
  };
  const friend = {
    id: "f1", name: "Kiran Rao", lent: "600000.00", returned: "600000.00", returned_bank: "100000.00", returned_cash: "500000.00",
    cash: [{ id: 3, amount: "500000.00", paid_on: null, note: "At home" }], open_balance: "0.00", settled: true, returned_pct: "100.0",
    cash_pct: "83.3", last_day: "2026-07-01", confirmed: true, why: "", txn_id: 9,
  };
  const sent = (get: ReturnType<typeof show>) => {
    const [url, init] = get.mock.calls.find(([, i]) => i?.method && i.method !== "GET")!;
    return { url, method: init!.method, body: init!.body ? JSON.parse(String(init!.body)) : null };
  };
  it("shows a loan settled partly in cash, and that only your word proves the cash", async () => {
    const get = show(answer({ friends: [friend] }));
    await toFriends();
    const settled = (await screen.findByText("Returned in full (1)")).closest("details")!;
    expect(settled.textContent).toMatch(/Back by bank₹1,00,000.*In cash, you said so₹5,00,000.*Settled₹0/);
    expect(within(settled).queryByRole("button", { name: /Not a loan/ })).toBeNull();
    fireEvent.click(within(settled).getByText("Cash"));
    const dialog = await screen.findByRole("dialog", { name: "Came back in cash" });
    expect(dialog.textContent).toMatch(/no bank balance or net worth counts it.*day not known.*At home/);
    fireEvent.change(within(dialog).getByLabelText(/Amount/), { target: { value: "₹1,000" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Add cash" }));
    await waitFor(() => expect(sent(get)).toMatchObject({ url: "/api/friends/f1/cash", body: { amount: "1000", paid_on: null, note: "" } }));
  });

  const floating = {
    ...loan, rate: "8.10", rates: [{ since: "2026-06-10", rate: "7.20" }, { since: "2026-09-01", rate: "7.65" }, { since: "2027-01-01", rate: "8.10" }],
    monthly_rest: true, co_borrowers: [{ pan_id: "p3", label: "Kiran" }], ends_on: "2035-04-30",
    repayment: {
      principal_repaid: "3200.00", principal_pct: "0.6", interest_paid: "5800.00", ends_on: "2035-04-30",
      first_ends_on: "2034-06-30", months_later: 10,
      years: [
        { year: 2026, interest: "5800.00", principal: "3200.00", planned_interest: "0.00", planned_principal: "0.00" },
        { year: 2027, interest: "0.00", principal: "0.00", planned_interest: "30000.00", planned_principal: "24000.00" },
      ],
    },
  };

  it("shows a floating rate, what was repaid and how the end moved", async () => {
    show(answer({ loans: [floating] }));
    const card = await screen.findByRole("group", { name: "Home loan, Sample Bank" });
    expect(card.textContent).toMatch(/Principal repaid₹3,200Still owed₹5,00,000/);
    expect(card.textContent).toMatch(/Interest8.1% a yearwas 7.2%, then 7.65%Interest paid so far₹5,800/);
    expect(card.textContent).toContain("Ends, estimatedApr 2035was Jun 2034, 10 months earlier");
    expect(card.textContent).toContain("also on the papers: Kiran");
    expect(within(card).getByRole("img", { name: /from 2026 to 2027/ })).toBeTruthy();
    fireEvent.click(within(card).getByRole("button", { name: "Show as table: Home loan, Sample Bank" }));
    expect(within(card).getAllByRole("row").map((r) => r.textContent)).toEqual([
      "YearPrincipalInterest", "2026Rate 7.65%₹3,200₹5,800", "2027Rate 8.1%plan ₹24,000plan ₹30,000",
    ]);
  });

  it("saves a change of the rate and who else is on the papers", async () => {
    const people = [...answer().people, { pan_id: "p3", label: "Kiran" }];
    const get = show(answer({ loans: [floating], people }));
    fireEvent.click(await screen.findByRole("button", { name: "Edit: Home loan, Sample Bank" }));
    expect((screen.getByLabelText(/First interest rate/) as HTMLInputElement).value).toBe("7.20");
    fireEvent.click(screen.getByRole("button", { name: "Remove change 2" }));
    fireEvent.change(screen.getByLabelText("New rate, %, change 1"), { target: { value: "7.5" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(onChanged).toHaveBeenCalled());
    expect(sent(get).body).toMatchObject({
      rate: null, rates: [{ since: "2026-06-10", rate: "7.20" }, { since: "2026-09-01", rate: "7.5" }],
      monthly_rest: true, co_borrowers: ["p3"],
    });
  });

  it("says which bank payments the borrowed money came in by", async () => {
    const saved = { ...loan, received: loan.amount, received_count: 2 };
    show(answer({ loans: [saved, { ...saved, id: 2, lender: "Other Bank", received: "1000.00", received_count: 1 }] }));
    const [whole, part] = (await screen.findAllByText(/in the bank/)).map((e) => e.textContent);
    expect(whole).toBe("in the bank, 2 payments");
    expect(part).toBe("₹1,000 in the bank, 1 payment");
  });

  it("counts a loan as settled when the server does, and still shows the few rupees", async () => {
    show(answer({ friends: [{ ...friend, open_balance: "-2.00" }, { ...friend, id: "f2", name: "Meera Iyer", open_balance: "-20.00", settled: false }] }));
    await toFriends();
    const settled = (await screen.findByText("Returned in full (1)")).closest("details")!;
    expect(settled.textContent).toMatch(/Kiran Rao.*Settled, over by₹2/);
    expect(document.body.textContent).toMatch(/Meera Iyer.*You owe them₹20/);
  });

  it("asks who a payment that names nobody was for", async () => {
    const get = show(answer({
      loans: [], loans_total: null,
      unnamed: [{ txn_id: 12, day: "2026-05-03", direction: "out", account: "Sample Bank ••1111", owner_label: "Asha", payee: "TPT", amount: "350000.00", said: false, about: { note: null, written_on: null, suggestion: null, friend: null, friend_said: false, asks_friend: true } }],
    }));
    fireEvent.change(await screen.findByLabelText("Lent to"), { target: { value: "Meera Iyer" } });
    fireEvent.change(screen.getByLabelText("Note"), { target: { value: "For her shop" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(sent(get)).toMatchObject({ url: "/api/bank/notes", body: { txn_id: 12, note: "For her shop", friend: "Meera Iyer" } }));
  });

  it("asks for one person's part and says what it is part of", async () => {
    const get = show(answer({ loans: [{ ...loan, owed_here: "300000.00" }] }), { panId: "p1" });
    expect((await screen.findByText(/^Of/)).textContent).toContain("5,00,000");
    expect(get.mock.calls.map((call) => call[0])).toContain("/api/loans?pan_id=p1");
  });

  it("hides amounts and a private lender in privacy mode", async () => {
    show(answer({ loans: [{ ...loan, kind: "family", lender: "Kiran Rao", note: "Secret" }], friends: [friend] }), { privacy: true });
    await screen.findByRole("group", { name: /Family loan/ });
    expect(document.body.textContent).not.toMatch(/Kiran|Secret|At home|5,00,000|4,500/);
  });

  it("says how to add the first one", async () => {
    show(answer({ loans: [], loans_total: null }));
    await screen.findByRole("heading", { name: "No loans" });
    expect(screen.queryByRole("group", { name: "Assets" })).toBeNull();
  });


  it("adds a loan with each borrower's share", async () => {
    const get = show(answer({ loans: [], loans_total: null, properties: [] }), { panId: "p1" });
    fireEvent.click(await screen.findByRole("button", { name: "Add a loan" }));
    const form = await screen.findByRole("dialog", { name: "Add a loan" });
    const type = (name: string | RegExp, value: string) =>
      fireEvent.change(within(form).getByLabelText(name), { target: { value } });
    type("Lender", "Sample Bank");
    type(/Amount borrowed/, "5,00,000");
    type("Start date", "2026-06-10");
    type("Asha", "60");
    expect(within(form).getByRole("status").textContent).toContain("100%");
    type("Ravi", "40");
    expect(within(form).getByRole("status").textContent).toBe("");
    fireEvent.click(within(form).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(onChanged).toHaveBeenCalled());
    const { url, body } = sent(get);
    expect(url).toBe("/api/loans");
    expect(body).toMatchObject({
      lender: "Sample Bank", lender_id: null, amount: "500000", rate: null, term_months: null, property_id: null,
      borrowers: [{ pan_id: "p1", share: "60" }, { pan_id: "p2", share: "40" }],
    });
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("folds closed loans away, after the rest", async () => {
    show(answer({ loans: [{ ...loan, id: 2, lender: "Old Bank", how: "closed", owed: "0.00", owed_here: "0.00", closed_on: "2026-07-01" }, loan] }));
    await screen.findByRole("group", { name: "Home loan, Sample Bank" });
    const old = screen.getByText("Closed (1)").closest("details")!;
    expect(old.open).toBe(false);
    expect(old.textContent).toContain("Old Bank");
    expect(screen.getAllByRole("list").map((l) => l.getAttribute("aria-label")).filter(Boolean)).toEqual([
      "Loans", "Closed loans",
    ]);
  });

  it("shows a finished loan in a row, with what isn't known as such", async () => {
    const tv = {
      ...loan, id: 3, purpose: "TV", lender: null, store: "Sample Mart", kind: "other", how: "closed", closed: true, amount: null,
      start_date: null, owed: "0.00", owed_here: "0.00", owed_as_of: null, emi: "3000.00", term_months: 6, paid_count: 0,
      paid: "0.00", paid_in_all: "18000.00", paid_in_all_from: "emi", paid_in_all_complete: true,
    };
    show(answer({ loans: [
      { ...tv, price: "20000.00", down_payment: "3000.00", down_payment_certain: false, start_about: "2025-04" },
      { ...tv, id: 4, purpose: "Sofa", term_months: null, paid_in_all: null, paid_in_all_from: null, paid_in_all_complete: false },
      { ...tv, id: 5, purpose: null, kind: "personal", lender: "Sample Finance", store: null, term_months: null, amount: "15000.00",
        paid_count: 2, paid_in_all: "18500.00", paid_in_all_from: "bank", interest_paid: "3500.00", closed_on: "2025-09-10" },
      { ...tv, id: 6, purpose: "Laptop", paid_count: 1, paid_in_all: "3000.00", paid_in_all_from: "bank", paid_in_all_complete: false },
    ] }));
    const row = async (name: string) => (await screen.findByRole("group", { name, hidden: true })).textContent;
    expect(await row("TV: Loan, lender not known")).toMatch(
      /^TVLoan, lender not known · Sample Mart · .*₹3,000 × 6Paid in all₹18,000EMI × months, not from the bankPrice₹20,000Down payment ₹3,000, not certainFrom and toabout Apr 2025 to —/
    );
    expect(await row("Sofa: Loan, lender not known")).toMatch(/₹3,000 × —Paid in all—Borrowed—From and to—Pay/);
    expect(await row("Personal loan, Sample Finance")).toMatch(
      /Paid in all₹18,5002 payments in the bank₹3,500 of it interestBorrowed₹15,000From and to— to 10 Sep 2025/
    );
    expect(await row("Laptop: Loan, lender not known")).toContain("1 payment in the bank, maybe not all");
  });

  it("says which payments back only you said, and that a loan cost nothing", async () => {
    show(answer({ loans: [{
      ...loan, kind: "personal", lender: "Kiran Rao", how: "closed", owed: "0.00", owed_here: "0.00", owed_as_of: null,
      received: "500000.00", received_count: 2, paid_count: 5, said_count: 2,
      paid_in_all: "499999.00", paid_in_all_from: "bank", paid_in_all_complete: true, interest_paid: "0.00",
    }] }));
    const row = await screen.findByRole("group", { name: "Personal loan, Kiran Rao", hidden: true });
    expect(row.textContent).toMatch(/3 payments in the bank, 2 you saidNo interestBorrowed₹5,00,0002 payments in the bank/);
  });

  it("adds a payment back that no bank row shows, and takes it away", async () => {
    const said = [{ id: 9, amount: "2500.00", paid_on: null, note: "By card, for a hotel" }];
    const get = show({ ...answer(), has_bank: false, said, linked: [], found: [], found_count: 0 });
    fireEvent.click(await screen.findByRole("button", { name: "Payments: Home loan, Sample Bank" }));
    const part = await screen.findByRole("region", { name: "Paid back by card or in cash" });
    expect(part.textContent).toContain("By card, for a hotel— (day not known) · You said so₹2,500");
    fireEvent.click(within(part).getByRole("button", { name: "Add one" }));
    fireEvent.change(within(part).getByLabelText("Amount (₹)"), { target: { value: "1,200.50" } });
    fireEvent.change(within(part).getByLabelText(/^Note/), { target: { value: "In cash" } });
    fireEvent.click(within(part).getByRole("button", { name: "Add" }));
    await waitFor(() => expect(within(part).queryByRole("form")).toBeNull());
    expect(sent(get)).toMatchObject({
      url: "/api/loans/1/said-payments", body: { amount: "1200.50", paid_on: null, note: "In cash" },
    });
    fireEvent.click(within(part).getByRole("button", { name: /^Remove/ }));
    await waitFor(() => expect(get.mock.calls.map(([url]) => url)).toContain("/api/loans/1/said-payments/9/remove"));
  });

  it("saves a finished loan without its dates", async () => {
    const get = show(answer());
    fireEvent.click(await screen.findByRole("button", { name: "Add a loan" }));
    const form = await screen.findByRole("dialog", { name: "Add a loan" });
    const start = within(form).getByLabelText(/Start date/) as HTMLInputElement;
    const type = (label: RegExp, value: string) =>
      fireEvent.change(within(form).getByLabelText(label), { target: { value } });
    expect(start.required).toBe(true);
    fireEvent.click(within(form).getByRole("checkbox", { name: /Finished/ }));
    expect(start.required).toBe(false);
    type(/What it was for/, "TV");
    type(/Began about/, "2025-04");
    type(/Store/, "Sample Mart");
    type(/Down payment/, "3,000");
    fireEvent.click(within(form).getByRole("checkbox", { name: /not certain/ }));
    fireEvent.click(within(form).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(onChanged).toHaveBeenCalled());
    expect(sent(get)).toMatchObject({
      url: "/api/loans",
      body: {
        purpose: "TV", lender: "", start_date: null, start_about: "2025-04", closed: true, closed_on: null, store: "Sample Mart",
        price: null, down_payment: "3000", down_payment_certain: false, all_payments: false,
      },
    });
  });

  it("shows the plan's part for loans under the figures, and nothing without one", async () => {
    const text = "## Recommendations\n| Do | Who | By | Page |\n| --- | --- | --- | --- |\n" +
      "| Ask for a lower rate | Asha | 2027-01-20 | loans |\n| Pay advance tax | Asha | 2027-03-15 | tax |\n";
    vi.stubGlobal("fetch", vi.fn(async (url: string) => new Response(JSON.stringify(
      url === "/api/planning" ? { text, today: "2027-01-01" } : url === "/api/todo" ? { today: "2027-01-01", rows: [] } : answer()
    ), { headers: { "Content-Type": "application/json" } })));
    const { unmount } = render(<LoansPage privacy={false} panId="" onChanged={onChanged} />);
    const part = await screen.findByRole("region", { name: "To do and answers" });
    fireEvent.click(within(part).getByRole("button", { name: "1 to do" }));
    expect(within(part).getAllByRole("listitem").map((li) => li.textContent)).toEqual([
      "19 days leftBy 20 JanAsk for a lower rateWho: Asha",
    ]);
    // The figures come first; the plan opens the first part.
    expect(part.compareDocumentPosition(await screen.findByText("Net worth")) & Node.DOCUMENT_POSITION_PRECEDING).toBeTruthy();
    unmount();
    forgetAnswers();
    show(answer());
    await screen.findByText("Net worth");
    expect(screen.queryByRole("region", { name: "To do and answers" })).toBeNull();
  });

  it("asks before it deletes a loan", async () => {
    const get = show(answer());
    fireEvent.click(await screen.findByRole("button", { name: "Edit: Home loan, Sample Bank" }));
    fireEvent.click(await screen.findByRole("button", { name: "Delete…" }));
    expect(get.mock.calls.filter((call) => call[0] !== "/api/planning" && call[0] !== "/api/todo")).toHaveLength(1);
    fireEvent.click(await screen.findByRole("button", { name: "Delete loan" }));
    await waitFor(() => expect(onChanged).toHaveBeenCalled());
    expect(sent(get)).toEqual({ url: "/api/loans/1", method: "DELETE", body: null });
  });

  it("saves a balance, and in the holding what a property is worth and its owners", async () => {
    let get = show(answer());
    const save = async (open: string, name: string, value: string) => {
      get.mockClear();
      onChanged.mockClear();
      fireEvent.click(await screen.findByRole("button", { name: open }));
      const form = await screen.findByRole("dialog");
      fireEvent.change(within(form).getByLabelText(name), { target: { value } });
      if (open.startsWith("Owners")) fireEvent.change(within(form).getByLabelText("Asha"), { target: { value: "0" } });
      fireEvent.click(within(form).getByRole("button", { name: "Save" }));
      await waitFor(() => expect(onChanged).toHaveBeenCalled());
      return sent(get);
    };
    expect(await save("Balance: Home loan, Sample Bank", "Still owed (₹)", "4,90,000")).toMatchObject({
      url: "/api/loans/1/balances", body: { balance: "490000" },
    });
    cleanup();
    get = show(answer(), { home: 7 });
    expect(await save("Value: Sample Flat", "Whole property (₹)", "1200000")).toMatchObject({
      url: "/api/loans/properties/7/value", body: { value: "1200000" },
    });
    expect(await save("Owners: Sample Flat", "Ravi", "100")).toMatchObject({
      url: "/api/loans/properties/7/owners", body: { owners: [{ pan_id: "p2", share: "100" }] },
    });
  });

  it("links a payment, or all to its payee", async () => {
    const payment = {
      txn_id: 5, day: "2026-07-10", account: "Sample Bank 1234", owner_label: "Asha", payee: "EMI 000000123",
      amount: "4500.00", direction: "out", can_always: true, payee_count: 2, by_payee: false,
    };
    const get = show({ ...answer(), has_bank: true, said: [], linked: [], found: [payment, { ...payment, txn_id: 4 }], found_count: 2 });
    fireEvent.click(await screen.findByRole("button", { name: "Payments: Home loan, Sample Bank" }));
    const list = await screen.findByRole("region", { name: "Find payments" });
    expect(within(list).getAllByRole("button", { name: "Link" })).toHaveLength(2);
    fireEvent.click(within(list).getByRole("button", { name: "Always link this payee (2 payments)" }));
    await waitFor(() => expect(onChanged).toHaveBeenCalled());
    expect(sent(get)).toMatchObject({
      url: "/api/loans/1/payments", body: { txn_ids: [5], linked: true, always: true },
    });
  });
});
