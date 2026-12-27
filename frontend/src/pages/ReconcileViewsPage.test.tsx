import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ReconcileViewsPage } from "./ReconcileViewsPage";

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
const onImport = vi.fn();
const show = (view: "bank" | "units" = "bank") =>
  render(
    <ReconcileViewsPage
      view={view}
      onView={onView}
      unitMismatches={2}
      units={<div>units check</div>}
      privacy={false}
      initialOwner=""
      onImportStatements={onImport}
    />
  );

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

describe("ReconcileViewsPage", () => {
  it("keeps the units check as a view of its own, with a line on what it checks", () => {
    const mock = serve();
    show("units");
    expect(screen.getByText("units check")).toBeTruthy();
    expect(screen.getByText(/units on your fund and demat statements/)).toBeTruthy();
    expect(mock).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("tab", { name: "Bank and investments" }));
    expect(onView).toHaveBeenCalledWith("bank");
  });

  it("lists providers from the server and asks for the one chosen", async () => {
    const mock = serve();
    show();
    fireEvent.click(await screen.findByRole("button", { name: /^Zerodha/ }));
    await waitFor(() =>
      expect(mock.mock.calls.some(([u]) => String(u).includes("provider=Zerodha"))).toBe(true)
    );
  });

  it("asks for bank statements when there are none", async () => {
    serve({ ...RECONCILE, has_statements: false, items: [], loops: [], missing: [] });
    show();
    fireEvent.click(await screen.findByRole("button", { name: "Import bank statements" }));
    expect(onImport).toHaveBeenCalled();
  });

  it("links a chosen payment to an investment, and shows — for what can't be checked", async () => {
    const mock = serve();
    show();
    expect(await screen.findByText("Statements still needed")).toBeTruthy();
    expect(screen.getByText("Statement missing")).toBeTruthy();
    expect(screen.getAllByText("—").length).toBeGreaterThan(1);
    const link = screen.getByRole("button", { name: "Link chosen" }) as HTMLButtonElement;
    expect(link.disabled).toBe(true);
    fireEvent.click(screen.getByRole("checkbox"));
    fireEvent.click(link);
    await waitFor(() => expect(mock.mock.calls.some(([u]) => String(u).includes("/links"))).toBe(true));
    const call = mock.mock.calls.find(([u]) => String(u).includes("/links"));
    expect(JSON.parse(String(call?.[1]?.body))).toEqual({ txn_ids: [9], movements: ["ev:1"], linked: true });
  });
});
