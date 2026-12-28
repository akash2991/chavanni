import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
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
const answer = (more: object = {}) => ({
  as_of: "2026-12-20", total_assets: "1000000.00", loans_total: { owed: "500000.00", lent: "0.00" },
  net_worth: "500000.00", loans: [loan], people: [],
  properties: [
    { instrument_id: 7, name: "Sample Flat", value: "1000000.00", value_date: "2026-06-10", at_purchase_price: true, owed: "500000.00", equity: "500000.00" },
  ],
  ...more,
});
const show = (body: object, props: { privacy?: boolean; panId?: string } = {}) => {
  const get = vi.fn(async (_url: string) => new Response(JSON.stringify(body), { headers: { "Content-Type": "application/json" } }));
  vi.stubGlobal("fetch", get);
  render(<LoansPage privacy={props.privacy ?? false} panId={props.panId ?? ""} />);
  return get;
};

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("LoansPage", () => {
  it("shows a house and its loan, and says once why the amount is an estimate", async () => {
    show(answer());
    const card = await screen.findByRole("group", { name: "Home loan, Sample Bank" });
    expect(card.textContent).toContain("Asha 60%, Ravi 40%");
    expect(card.textContent).toContain("Paid, 2 payments");
    expect(card.textContent).toContain("Purchase price, 10 Jun");
    expect(card.textContent).toContain("Home equity");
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
});
