import type React from "react";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { openPart } from "../testParts";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Units } from "../components/reconcile/Units";
import { ReconcileV2, type ReconcileView } from "./ReconcileV2";

const movement = { key: "ev:1", day: "2025-05-06", name: "Sample Flexi Cap Fund", amount: "5000.00", usd: null };
const RECONCILE = {
  has_statements: true,
  owners: [{ id: "p2", label: "Ravi", kind: "person", has_account: false }],
  years: ["2025-26"],
  providers: [
    { name: "Mutual funds", matched: 0, open: 1, not_checkable: 1, state: "open" },
    { name: "Zerodha", matched: 4, open: 0, not_checkable: 0, state: "closed" },
  ],
  loops: [
    {
      owner_id: "p2", owner_label: "Ravi", fy: "2025-26", provider: "Mutual funds", direction: "out", recorded: "5000.00", banked: "0.00",
      bank_extra: "0.00", difference: "0.00", checkable_pct: "0.0",
      counts: { matched: 0, matched_family: 0, ambiguous: 0, no_payment: 0, no_investment: 0, not_checkable: 1 },
      amounts: {}, state: "partly_checked",
    },
  ],
  items: [
    {
      status: "ambiguous", provider: "Mutual funds", owner_id: "p2", owner_label: "Ravi",
      direction: "out", day: "2025-05-06", fy: "2025-26", recorded: "5000.00", banked: null,
      difference: "5000.00", source: "auto", why: "More than one payment and record fit equally well.",
      movements: [movement], payments: [], candidate_movements: [],
      candidate_payments: [
        {
          txn_id: 9, day: "2025-05-05", account: "HDFC Bank ••1111", owner_label: "Asha",
          text: "FUND HOUSE", amount: "5000.00", extra: null,
        },
      ],
    },
  ],
  item_count: 1,
  groups: [
    {
      id: "0123456789abcdef", cause: "several_fit", needs_attention: true, provider: "Mutual funds", name: "",
      owner_ids: ["p2"], owner_labels: ["Ravi"], count: 1, money_out: "5000.00", money_in: null,
      start: "2025-05-06", end: "2025-05-06",
    },
    ...Array.from({ length: 7 }, (_, i) => ({
      id: `000000000000000${i}`, cause: "not_in_records", needs_attention: true,
      provider: "Deposits and savings schemes", name: `••123${i}`, owner_ids: ["p1"], owner_labels: ["Asha"],
      count: 13, money_out: "12000.00", money_in: "13000.00", start: "2025-04-05", end: "2026-04-05",
    })),
    {
      id: "fedcba9876543210", cause: "exchange_rate", needs_attention: false, provider: "INDmoney", name: "",
      owner_ids: ["p1"], owner_labels: ["Asha"], count: 3, money_out: "9000.00", money_in: null,
      start: "2025-05-06", end: "2025-07-06",
    },
  ],
  total: { matched: 1520, matched_amount: "450000.00", to_look_at: 8, unchecked: 1, unchecked_amount: "5000.00" },
  people: [
    { owner_id: "p1", owner_label: "Asha", matched: 1500, matched_amount: "440000.00", to_look_at: 7, unchecked: 0, unchecked_amount: "0.00" },
    { owner_id: "p2", owner_label: "Ravi", matched: 20, matched_amount: "10000.00", to_look_at: 1, unchecked: 1, unchecked_amount: "5000.00" },
  ],
  missing: [
    { owner_label: "Ravi", kind: "bank", start: "2025-05", end: "2025-07", sources: ["SBI"], count: 1, amount: "5000.00" },
  ],
  broker_funds: [
    {
      owner_label: "Asha", broker: "Zerodha", period_from: "2025-04-01", period_to: "2026-03-31",
      opening: "0.00", paid_in: "5000.00", paid_out: "2000.00", purchases: "3000.00", sales: "1000.00",
      charges: "10.00", closing: "990.00", closes: true, settled: "2000.00", traded: null, trade_gap: null,
    },
  ],
  family: { both_sides_count: 0, both_sides_amount: "0.00", one_side_count: 1, one_side_amount: "2000.00" },
  problems: [],
};

function serve(first: object = RECONCILE) {
  const mock = vi.fn((url: RequestInfo | URL, _init?: RequestInit) =>
    Promise.resolve(
      new Response(JSON.stringify(String(url).includes("/links") ? { changed: 1 } : first))
    )
  );
  vi.stubGlobal("fetch", mock);
  return mock;
}
const onView = vi.fn();
const show = (view: ReconcileView = "bank", privacy = false, owner = "") =>
  render(
    <ReconcileV2
      view={view}
      onView={onView}
      unitMismatches={2}
      units={<div>units check</div>}
      privacy={privacy}
      owner={owner}
    />
  );

afterEach(() => {
  localStorage.clear();
  cleanup();
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

describe("ReconcileV2", () => {
  it("keeps the units check as a part with its old address, under the same figures", async () => {
    serve();
    show("units");
    expect(screen.getByText("units check")).toBeTruthy();
    expect(await screen.findByRole("region", { name: "At a glance" })).toBeTruthy();
    expect(screen.getByText("units check")).toBeTruthy();
    expect(screen.getByRole("button", { name: /^Units/ }).getAttribute("aria-current")).toBe("true");
    expect(screen.queryByText("Missing from your records")).toBeNull();
    openPart("To look at");
    expect(onView).toHaveBeenCalledWith("bank");
  });

  it("shows the units check also when the bank comparison can't be shown", async () => {
    serve({ ...RECONCILE, has_statements: false, items: [], loops: [], missing: [] });
    show("units");
    await waitFor(() => expect(screen.getByRole("button", { name: "Bank and investments" })).toBeTruthy());
    expect(screen.getByText("units check")).toBeTruthy();
  });

  it("shows what matched, what is open and what is missing first, with one card per person", async () => {
    const mock = serve();
    show();
    const glance = await screen.findByRole("region", { name: "At a glance" });
    expect(glance.textContent).toMatch(/Matched1,520.*To look at8.*Statement missing1.*1 statement needed/);
    openPart("By person");
    expect(within(screen.getByRole("group", { name: "Asha" })).getByText("7 to look at")).toBeTruthy();
    expect(screen.getByRole("region", { name: "At a glance" })).toBe(glance);
    // The page itself asks for no items: a group or list loads its own when it is opened.
    expect(mock.mock.calls.map(([u]) => String(u))).toEqual(["/api/bank/reconcile?limit=0"]);
  });

  it("groups what is open by cause, five at a time, and narrows it to one person", async () => {
    serve();
    show();
    const deposits = () => screen.queryAllByRole("button", { name: /^Deposit ••123/ });
    await screen.findByText("Missing from your records");
    expect(deposits()).toHaveLength(5);
    fireEvent.click(screen.getByRole("button", { name: /^Show all 7/ }));
    expect(deposits()).toHaveLength(7);
    openPart("By person");
    fireEvent.click(screen.getByRole("button", { name: "Show these: Ravi" }));
    // Choosing a person goes back to what is open, for that person.
    expect(deposits()).toHaveLength(0);
    expect(screen.getByRole("heading", { name: "To look at · Ravi" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Show everyone" }));
    expect(deposits()).toHaveLength(5);
  });

  it("keeps what needs nothing apart, but in view on request", async () => {
    serve();
    show();
    await screen.findByText("Missing from your records");
    expect(screen.queryByText("Same dollars, another rate")).toBeNull();
    openPart("Everything else");
    fireEvent.click(screen.getByRole("button", { name: /^Nothing to do/ }));
    expect(screen.getByText("Same dollars, another rate")).toBeTruthy();
  });

  it("asks for ten items at a time", async () => {
    const mock = serve({ ...RECONCILE, item_count: 25 });
    show();
    await screen.findByRole("navigation", { name: "Parts of Reconcile" });
    openPart("Everything else");
    fireEvent.click(await screen.findByRole("button", { name: /^Matched/ }));
    expect(await screen.findByText("1 to 10 of 25")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    await waitFor(() =>
      expect(mock.mock.calls.map(([u]) => String(u))).toContain("/api/bank/reconcile?show=matched&limit=10&offset=10")
    );
  });

  it("hides the bank's words, account digits and amounts in privacy mode", async () => {
    const item = { ...RECONCILE.items[0], payments: RECONCILE.items[0].candidate_payments, movements: [] };
    serve({ ...RECONCILE, items: [item] });
    const { container } = show("bank", true);
    fireEvent.click(await screen.findByRole("button", { name: /^Mutual funds/ }));
    expect((await screen.findAllByText("Name hidden")).length).toBeGreaterThan(0);
    expect(container.textContent).not.toMatch(/FUND HOUSE|(?<!•)••\s?\d|₹\s?\d/);
  });

  it("puts units that differ first, a page at a time, each with its fix", () => {
    const row = {
      account_id: 1, account_label: "Folio 1", owner_pan: null, instrument_id: 1, instrument_name: "Sample Fund", isin: null,
      as_of: "2026-03-31", source_kind: "cas_cams", reported_units: "10", computed_units: "10", diff_units: "0",
      reported_value: "1000", status: "match", scope: "account", breakdown: [], note: "", transcribed_by_agent: false,
      corporate_action_hint: null, outside_broker_hint: null,
    };
    const rows = [
      ...Array.from({ length: 20 }, (_, i) => ({ ...row, instrument_id: i })),
      { ...row, instrument_id: 99, instrument_name: "Odd Fund", status: "mismatch", diff_units: "2" },
    ] as unknown as React.ComponentProps<typeof Units>["rows"];
    const onFix = vi.fn();
    render(<Units rows={rows} privacy={false} onFixOpeningLot={onFix} />);
    const list = screen.getByRole("list", { name: "Units" });
    expect(within(list).getAllByRole("listitem")).toHaveLength(15);
    expect(within(list).getAllByRole("listitem")[0].textContent).toContain("Odd Fund");
    fireEvent.click(screen.getByRole("button", { name: "Inspect / fix Odd Fund" }));
    expect(onFix).toHaveBeenCalledOnce();
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(within(list).getAllByRole("listitem")).toHaveLength(6);
  });

  it("shows the person chosen in the header", async () => {
    const mock = serve();
    show("bank", false, "p2");
    await screen.findByRole("navigation", { name: "Parts of Reconcile" });
    expect(String(mock.mock.calls[0][0])).toContain("owner=p2");
    expect(screen.queryByRole("button", { name: /^By person/ })).toBeNull();
  });

  it("asks for bank statements when there are none", async () => {
    serve({ ...RECONCILE, has_statements: false, items: [], loops: [], missing: [] });
    show();
    const link = await screen.findByRole("link", { name: /Open Import & export/ });
    expect(link.getAttribute("href")).toBe("#files?tab=bank");
  });

  it("links a chosen payment to an investment, and shows — for what can't be checked", async () => {
    const mock = serve();
    show();
    await screen.findByRole("navigation", { name: "Parts of Reconcile" });
    openPart("Statements needed");
    expect(screen.getByText("Statements still needed")).toBeTruthy();
    openPart("Everything else");
    fireEvent.click(screen.getByRole("button", { name: /^By person and year/ }));
    expect(screen.getAllByText("—").length).toBeGreaterThan(1);
    openPart("To look at");
    fireEvent.click(screen.getByRole("button", { name: /^Mutual funds.*Ravi/ }));
    const link = await screen.findByRole("button", { name: "Link chosen" }) as HTMLButtonElement;
    expect(link.disabled).toBe(true);
    fireEvent.click(screen.getByRole("checkbox"));
    fireEvent.click(link);
    await waitFor(() => expect(mock.mock.calls.some(([u]) => String(u).includes("/links"))).toBe(true));
    const call = mock.mock.calls.find(([u]) => String(u).includes("/links"));
    expect(JSON.parse(String(call?.[1]?.body))).toEqual({ txn_ids: [9], movements: ["ev:1"], linked: true });
  });
});
