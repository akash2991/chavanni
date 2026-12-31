import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ClosedInvestments } from "./ClosedInvestments";

const IN = { profit_pct: "10.0", held_days: 365, xirr_pct: "10.0", xirr_annualised: true, no_growth: false };
const UNKNOWN = { profit_pct: null, held_days: null, xirr_pct: null, xirr_annualised: false, no_growth: false };
const row = (name: string, group: string, profit: string | null, more: object = {}) => ({
  instrument_id: name.length, name, group, pan_id: "p1", label: "Ravi", opened_on: "2024-04-01", closed_on: "2025-04-01",
  put_in: profit && "1000.00", came_back: profit && String(1000 + Number(profit)), profit,
  reason: profit ? null : "a sale has no known price", undated_reason: profit ? null : "a sale has no known price",
  before_charges: false, ...(profit ? IN : UNKNOWN), ...more,
});
const sum = (id: string, label: string, count: number, profit: string, unknown_count = 0, more: object = {}) => ({
  id, label, put_in: "1000.00", came_back: "1100.00", profit, count, unknown_count, before_charges_count: 0,
  undated: unknown_count > 0 ? ["Unclear Deposit X"] : [], ...(unknown_count > 0 ? UNKNOWN : IN), ...more,
});
const ANSWER = {
  groups: [sum("mutual_funds", "Mutual funds", 2, "-50.00"), sum("fixed_deposits", "Fixed deposits", 2, "100.00", 1)],
  profit_groups: [sum("mutual_funds", "Mutual funds", 1, "100.00"), sum("fixed_deposits", "Fixed deposits", 1, "100.00")],
  loss_groups: [sum("mutual_funds", "Mutual funds", 1, "-150.00")],
  total: sum("total", "Total", 4, "50.00", 1),
  rows: [
    row("Sample Fund", "mutual_funds", "-150.00"), row("Sample Good Fund", "mutual_funds", "100.00"),
    row("Sample Deposit", "fixed_deposits", "100.00"), row("Unclear Deposit X", "fixed_deposits", null),
  ],
};
const show = async (answer: object) => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(answer), { headers: { "Content-Type": "application/json" } })));
  render(<ClosedInvestments bucket="all" panId="" refreshToken={{}} privacy={false} />);
};
afterEach(() => { cleanup(); localStorage.clear(); vi.unstubAllGlobals(); });

it("lists what was closed by type, down to each investment's profit or loss", async () => {
  await show(ANSWER);
  fireEvent.click(await screen.findByRole("button", { name: "Fixed deposits (2)" }));
  const text = screen.getByRole("table", { name: "Investments" }).textContent!;
  expect(text).toContain("Sample Deposit · Ravi");
  expect(text).toContain("Not known: a sale has no known price.");
  expect(document.body.textContent).toContain("1 investment left out of the totals");
});

it("shows how long the money was in and what it made a year, and marks a time without growth", async () => {
  const flat = { held_days: 567, profit_pct: "0.0", xirr_pct: "0.0", no_growth: true };
  await show({
    groups: [sum("property", "Property", 1, "0.00", 0, flat), sum("fixed_deposits", "Fixed deposits", 2, "100.00", 1)],
    profit_groups: [], loss_groups: [], total: sum("total", "Total", 3, "100.00", 1),
    rows: [row("Sample Plot", "property", "0.00", flat), row("Sample Deposit", "fixed_deposits", "100.00", { held_days: 100, xirr_annualised: false })],
  });
  // On the type's own line, before it is opened.
  const line = await screen.findByRole("row", { name: /Property/ });
  expect(line.textContent).toContain("No growth for 1 y 7 m · 0.0% a year");
  // Without every date there is no rate, and it says for which.
  expect(screen.getByRole("row", { name: /Fixed deposits/ }).textContent).toContain("— not known for Unclear Deposit X");
  fireEvent.click(screen.getByRole("button", { name: "Fixed deposits (2)" }));
  const deposit = screen.getByRole("row", { name: /Sample Deposit/ }).textContent;
  expect(deposit).toContain("3 m · 10.0%");
  expect(deposit).not.toMatch(/a year|No growth/);
});

it("shows only the losses when asked", async () => {
  await show(ANSWER);
  fireEvent.click(await screen.findByRole("button", { name: "Loss" }));
  const text = screen.getByRole("table", { name: "Closed investments" }).textContent!;
  expect(text).toContain("Mutual funds (1)");
  expect(text).toContain("−₹150");
  expect(text).not.toContain("Fixed deposits");
});

it("says so when nothing was closed", async () => {
  await show({ groups: [], profit_groups: [], loss_groups: [], total: sum("total", "Total", 0, "0.00"), rows: [] });
  expect(await screen.findByText("Nothing closed yet.")).toBeTruthy();
});
