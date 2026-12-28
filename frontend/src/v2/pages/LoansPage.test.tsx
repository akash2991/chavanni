import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { LoansPage } from "./LoansPage";

const loan = {
  id: 1, name: "Home loan from Sample Bank", lender: "Sample Bank", lender_id: null, kind: "home",
  amount: "500000.00", start_date: "2026-06-10",
  borrowers: [{ pan_id: "p1", label: "Asha", share: "60" }, { pan_id: "p2", label: "Ravi", share: "40" }],
  rate: null, term_months: null, emi: "4500.00", property_id: 7, note: "", closed_on: null, balances: [],
  owed: "500000.00", owed_here: "500000.00", lent_here: false, in_family: false, owed_as_of: "2026-06-10",
  how: "borrowed", estimated: true, explanation: "EMIs paid aren't taken off.",
  paid: "9000.00", paid_count: 2, last_paid_on: "2026-08-10",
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
  as_of: "2026-12-20", total_assets: "1000000.00", loans_total: { owed: "500000.00", lent: "0.00" },
  net_worth: "500000.00", loans: [loan], people: [{ pan_id: "p1", label: "Asha" }, { pan_id: "p2", label: "Ravi" }],
  properties: [
    { instrument_id: 7, name: "Sample Flat", value: "1000000.00", value_date: "2026-06-10", at_purchase_price: true, owed: "500000.00", equity: "500000.00", details },
  ],
  ...more,
});
const onChanged = vi.fn();
const show = (body: object, props: { privacy?: boolean; panId?: string } = {}) => {
  const get = vi.fn(async (_url: string, _init?: RequestInit) => new Response(JSON.stringify(body), { headers: { "Content-Type": "application/json" } }));
  vi.stubGlobal("fetch", get);
  render(<LoansPage privacy={props.privacy ?? false} panId={props.panId ?? ""} onChanged={onChanged} onAddProperty={vi.fn()} />);
  return get;
};

afterEach(() => {
  cleanup();
  onChanged.mockClear();
  vi.unstubAllGlobals();
});

describe("LoansPage", () => {
  it("shows a house and its loan, and says once why the amount is an estimate", async () => {
    show(answer());
    const card = await screen.findByRole("group", { name: "Home loan, Sample Bank" });
    expect(card.textContent).toContain("Asha 60%, Ravi 40%");
    expect(card.textContent).toContain("Paid, 2 payments");
    expect(card.textContent).toContain("For Sample Flat");
    const flat = screen.getByRole("group", { name: "Sample Flat" });
    expect(flat.textContent).toContain("Price paid · 10 Jun");
    expect(flat.textContent).toContain("Home equity");
    expect(flat.querySelector("details")!.open).toBe(false);
    expect(flat.querySelector("details")!.textContent).toMatch(/Kiran Rao · 1 Jun.*Stamp duty · Ravi/);
    const [mark, ...others] = within(card).getAllByRole("button", { name: /estimated/i });
    expect(others).toEqual([]);
    fireEvent.click(mark);
    await screen.findByText("EMIs paid aren't taken off.");
    expect(screen.getByRole("group", { name: "Net worth" }).textContent).toContain("5,00,000");
  });

  it("asks for one person's part and says what it is part of", async () => {
    const get = show(answer({ loans: [{ ...loan, owed_here: "300000.00" }] }), { panId: "p1" });
    expect((await screen.findByText(/^Of/)).textContent).toContain("5,00,000");
    expect(get.mock.calls[0][0]).toBe("/api/loans?pan_id=p1");
  });

  it("hides amounts and a private lender in privacy mode", async () => {
    show(answer({ loans: [{ ...loan, kind: "family", lender: "Kiran Rao", note: "Secret" }] }), { privacy: true });
    await screen.findByRole("group", { name: /Family loan/ });
    expect(document.body.textContent).not.toMatch(/Kiran|Secret|5,00,000|4,500/);
  });

  it("says how to add the first one", async () => {
    show(answer({ loans: [], loans_total: null }));
    await screen.findByRole("heading", { name: "No loans" });
    expect(screen.queryByRole("group", { name: "Assets" })).toBeNull();
  });

  const sent = (get: ReturnType<typeof show>) => {
    const [url, init] = get.mock.calls.find(([, i]) => i?.method && i.method !== "GET")!;
    return { url, method: init!.method, body: init!.body ? JSON.parse(String(init!.body)) : null };
  };

  it("adds a loan with each borrower's share", async () => {
    const get = show(answer({ loans: [], loans_total: null, properties: [] }), { panId: "p1" });
    fireEvent.click(await screen.findByRole("button", { name: "Add a loan" }));
    const form = await screen.findByRole("dialog", { name: "Add a loan" });
    const type = (name: string | RegExp, value: string) =>
      fireEvent.change(within(form).getByLabelText(name), { target: { value } });
    type("Lender", "Sample Bank");
    type("Amount borrowed (₹)", "5,00,000");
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

  it("folds closed loans away, after the property", async () => {
    show(answer({ loans: [{ ...loan, id: 2, lender: "Old Bank", how: "closed", owed: "0.00", owed_here: "0.00", closed_on: "2026-07-01" }, loan] }));
    await screen.findByRole("group", { name: "Home loan, Sample Bank" });
    const old = screen.getByText("Closed (1)").closest("details")!;
    expect(old.open).toBe(false);
    expect(old.textContent).toContain("Old Bank");
    expect(screen.getAllByRole("list").map((l) => l.getAttribute("aria-label")).filter(Boolean)).toEqual([
      "Loans", "Property", "Closed loans",
    ]);
  });

  it("asks before it deletes a loan", async () => {
    const get = show(answer());
    fireEvent.click(await screen.findByRole("button", { name: "Edit: Home loan, Sample Bank" }));
    fireEvent.click(await screen.findByRole("button", { name: "Delete…" }));
    expect(get.mock.calls).toHaveLength(1);
    fireEvent.click(await screen.findByRole("button", { name: "Delete loan" }));
    await waitFor(() => expect(onChanged).toHaveBeenCalled());
    expect(sent(get)).toEqual({ url: "/api/loans/1", method: "DELETE", body: null });
  });

  it("saves a balance, what the property is worth and its owners", async () => {
    const get = show(answer());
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
      amount: "4500.00", can_always: true, payee_count: 2, by_payee: false,
    };
    const get = show({ ...answer(), has_bank: true, linked: [], found: [payment, { ...payment, txn_id: 4 }], found_count: 2 });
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
