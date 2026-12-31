import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ClosedInvestments } from "./ClosedInvestments";

const row = (name: string, group: string, profit: string | null) => ({
  instrument_id: name.length, name, group, pan_id: "p1", label: "Ravi", opened_on: "2024-04-01", closed_on: "2025-04-01",
  put_in: profit && "1000.00", came_back: profit && String(1000 + Number(profit)), profit, profit_pct: profit && "10.0",
  xirr_pct: null, xirr_annualised: false, reason: profit ? null : "a sale has no known price", before_charges: false,
});
const sum = (id: string, label: string, count: number, profit: string, unknown_count = 0) => ({
  id, label, put_in: "1000.00", came_back: "1100.00", profit, count, unknown_count, before_charges_count: 0,
});
const ANSWER = {
  groups: [sum("mutual_funds", "Mutual funds", 2, "-50.00"), sum("fixed_deposits", "Fixed deposits", 2, "100.00", 1)],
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

it("shows only the losses when asked", async () => {
  await show(ANSWER);
  fireEvent.click(await screen.findByRole("button", { name: "Loss" }));
  const text = screen.getByRole("table", { name: "Closed investments" }).textContent!;
  expect(text).toContain("Mutual funds (1)");
  expect(text).toContain("−₹150");
  expect(text).not.toContain("Fixed deposits");
});

it("says so when nothing was closed", async () => {
  await show({ groups: [], total: sum("total", "Total", 0, "0.00"), rows: [] });
  expect(await screen.findByText("Nothing closed yet.")).toBeTruthy();
});
