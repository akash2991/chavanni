import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { components } from "../../api/schema";
import { useScopedReport } from "../../hooks/useScopedReport";
import { OverviewRealized } from "./OverviewRealized";

const figures = (gain: string | null, sale_value: string | null, cost: string | null, unknown = 0) => ({
  gain,
  sale_value,
  cost,
  sale_count: gain === null ? 0 : 1,
  unknown_count: unknown,
});
const inr = (...args: Parameters<typeof figures>) => ({ inr: figures(...args), native: null });
const row = (lifetime: object, by_fy: object, native_currency: string | null = null) => ({
  native_currency,
  lifetime,
  by_fy,
});

const US = { inr: figures("2967.50", "11007.50", "8040.00"), native: figures("29.00", "129.50", "100.50") };
const FUND = row(inr("-55.00", "45.00", "100.00", 1), { "2024-25": inr("-55.00", "45.00", "100.00", 1) });
const US_ROW = row(US, { "2025-26": US }, "USD");
const TOTAL = row(inr("2912.50", "11052.50", "8140.00", 1), {
  "2025-26": inr("2967.50", "11007.50", "8040.00"),
  "2024-25": inr("-55.00", "45.00", "100.00", 1),
});
const DATA = {
  fys: ["2025-26", "2024-25"],
  current_fy: "2026-27",
  classes: [
    { key: "mutual_funds", label: "Mutual funds", row: FUND, members: [{ pan_id: "p2", label: "Ravi", row: FUND }] },
    { key: "us_stocks_etfs", label: "US stocks & ETFs", row: US_ROW, members: [{ pan_id: "p1", label: "Asha", row: US_ROW }] },
  ],
  total: {
    key: "total",
    label: "Total",
    row: TOTAL,
    members: [
      { pan_id: "p1", label: "Asha", row: US_ROW },
      { pan_id: "p2", label: "Ravi", row: FUND },
    ],
  },
  holdings: [
    {
      instrument_id: 1, name: "Sample US ETF", pan_id: "p1", owner_label: "Asha", row: US_ROW,
      sales: [
        { event_id: 5, event_type: "SELL", sold_on: "2025-06-10", fy: "2025-26", units: "1", unknown_units: null, unknown_reason: null, ...US },
      ],
    },
    {
      instrument_id: 2, name: "Sample Flexi Cap Fund", pan_id: "p2", owner_label: "Ravi", row: FUND,
      sales: [
        { event_id: 6, event_type: "SWITCH_OUT", sold_on: "2024-06-10", fy: "2024-25", units: "10", unknown_units: "4", unknown_reason: "No earlier purchase on record.", ...inr("-55.00", "45.00", "100.00", 1) },
      ],
    },
  ],
  stt_inr: null as string | null,
};

const response = (body: object) => new Response(JSON.stringify(body));

function answer(body: object = DATA) {
  const mock = vi.fn().mockResolvedValueOnce(response(body));
  vi.stubGlobal("fetch", mock);
  return mock;
}

const onNavigate = vi.fn();
function Loaded({ panId = "", privacy = false }: { panId?: string; privacy?: boolean }) {
  const report = useScopedReport<components["schemas"]["RealizedProfitResponse"]>({
    path: "/api/realized-profit", panId, bucket: "all", refreshToken: 1, wanted: true,
  });
  return <OverviewRealized report={report} privacy={privacy} onNavigate={onNavigate} />;
}
const card = (props: { panId?: string; privacy?: boolean } = {}) => <Loaded {...props} />;
const cellsOf = (table: HTMLElement, name: RegExp) =>
  within(within(table).getByRole("row", { name })).getAllByRole("cell").map((c) => c.textContent);

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  onNavigate.mockReset();
});

describe("OverviewRealized", () => {
  it("shows profit by asset class and year, dollars first, with what is unknown counted", async () => {
    answer();
    render(card());
    const table = await screen.findByRole("table", { name: "Realized profit and loss" });
    expect(within(table).getAllByRole("columnheader").map((h) => h.textContent)).toEqual([
      "Sold", "Lifetime", "FY 2025-26", "FY 2024-25",
    ]);
    expect(cellsOf(table, /^US stocks/)).toEqual([
      "US stocks & ETFs", "▲ +$29.00+₹2,968", "▲ +$29.00+₹2,968", "No sales",
    ]);
    expect(cellsOf(table, /^Mutual funds/)).toEqual([
      "Mutual funds", "▼ −₹551 unknown", "No sales", "▼ −₹551 unknown",
    ]);
    expect(screen.getByText(/1 sale is left out/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Cost" }));
    expect(cellsOf(table, /^Total/)[1]).toContain("₹8,140");
    fireEvent.click(screen.getByRole("button", { name: "see Tax" }));
    expect(onNavigate).toHaveBeenCalledWith("tax");
  });

  it("leads with lifetime, this year and each asset class", async () => {
    answer();
    const { container } = render(card());
    await screen.findByRole("table");
    expect([...container.querySelectorAll("dl > div")].map((d) => d.textContent)).toEqual([
      "Lifetime▲ +₹2,913",
      "This year (FY 2026-27)No sales",
      "Mutual funds, lifetime▼ −₹55",
      "US stocks & ETFs, lifetime▲ +$29.00+₹2,968",
    ]);
  });

  it("splits by person when asked", async () => {
    answer();
    render(card());
    const table = await screen.findByRole("table", { name: "Realized profit and loss" });
    expect(within(table).queryByRole("row", { name: /^Asha/ })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "By person" }));
    expect(within(table).getAllByRole("row", { name: /^Asha/ })).toHaveLength(2);
  });

  it("opens to each sale, with the reason for what is unknown", async () => {
    answer();
    render(card());
    fireEvent.click(await screen.findByRole("button", { name: "Sales by holding" }));
    const table = screen.getByRole("table", { name: "Sales by holding" });
    expect(table.textContent).not.toContain("No earlier purchase");
    fireEvent.click(within(table).getByRole("button", { name: /Show sales of Sample Flexi Cap Fund/ }));
    const cells = cellsOf(table, /Switch out/);
    expect(cells[0]).toContain("10 units");
    expect(cells[0]).toContain("4 units left out. No earlier purchase on record.");
    expect(cells.slice(1)).toEqual(["▼ −₹55", "₹45", "₹100"]);
  });

  it("hides every amount in privacy mode", async () => {
    answer({ ...DATA, stt_inr: "12.00" });
    const { container } = render(card({ privacy: true }));
    fireEvent.click(await screen.findByRole("button", { name: "Sales by holding" }));
    fireEvent.click(screen.getByRole("button", { name: /Show sales of Sample US ETF/ }));
    expect(container.textContent).not.toMatch(/[₹$]\s?\d/);
  });

  it("shows nothing without sales, and never another person's figures while loading", async () => {
    const mock = answer();
    const { rerender, container } = render(card());
    await screen.findByRole("table");
    mock.mockResolvedValueOnce(
      response({ fys: [], current_fy: "2026-27", classes: [], total: null, holdings: [], stt_inr: null })
    );
    rerender(card({ panId: "p3" }));
    expect(container.textContent).toBe("");
    await waitFor(() => expect(mock).toHaveBeenCalledTimes(2));
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(container.textContent).toBe("");
    expect(String(mock.mock.calls[1][0])).toContain("pan_id=p3");
  });

  it("shows a load error and recovers", async () => {
    const mock = vi.fn().mockRejectedValueOnce(new TypeError("offline"));
    mock.mockResolvedValueOnce(response(DATA));
    vi.stubGlobal("fetch", mock);
    render(card());
    await screen.findByRole("alert");
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("table", { name: "Realized profit and loss" })).toBeTruthy();
    expect(screen.queryByRole("alert")).toBeNull();
  });
});
