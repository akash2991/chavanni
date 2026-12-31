import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { components } from "../../api/schema";
import { Deposits } from "./Deposits";

type Plan = components["schemas"]["DepositsResponse"];

const PLAN: Plan = {
  count: 4,
  next: { instrument_id: 7, name: "Sample FD", matures: "2027-02-10", days: 41, amount: "21200.00", amount_known: true },
  average_rate_pct: "7.25", without_rate: 1, undated: 1, overdue: 1, at_balance: 1, by: "month",
  periods: [{ period: "2027-01", amount: "0.00", count: 0 }, { period: "2027-02", amount: "21200.00", count: 1 }],
};
let served: Plan;
const go = vi.fn();
beforeEach(() => {
  served = PLAN;
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(served), { status: 200, headers: { "Content-Type": "application/json" } })));
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
const show = (privacy = false) =>
  render(<Deposits panId="" refreshToken={1} themeKey="t" privacy={privacy} onNavigate={go} />);

it("has the next deposit, the average rate and what comes back when, and says once what is left out", async () => {
  show();
  const next = await screen.findByRole("group", { name: "Next deposit to mature" });
  expect(next.textContent).toMatch(/21,200.*in 41 days.*Average interest rate.*7\.25%.*Rate not known for 1 deposit/);
  fireEvent.click(within(next).getByRole("button", { name: "Sample FD" }));
  expect(go).toHaveBeenCalledWith("holdings", { instrumentId: 7 });
  const chart = screen.getByRole("heading", { name: "When deposits mature" }).closest("section")!;
  fireEvent.click(within(chart).getByRole("button", { name: /table/i }));
  expect(within(chart).getAllByRole("row")[2].textContent).toBe("Feb 202721,2001");
  expect(document.body.textContent).toContain("1 deposit at today's balance");
  expect(document.body.textContent).toContain("1 deposit not here: no maturity date is saved.");
  expect(document.body.textContent).toContain("1 deposit has matured but is still open here.");
});

it("shows — for a rate and a date nobody saved", async () => {
  served = { ...PLAN, count: 1, next: null, average_rate_pct: null, without_rate: 1, undated: 1, overdue: 0, at_balance: 0, periods: [] };
  show();
  const next = await screen.findByRole("group", { name: "Next deposit to mature" });
  expect(next.textContent).toMatch(/—.*No deposit has a maturity date to come.*Average interest rate—/);
  expect(next.textContent).not.toContain("₹0");
});

it("hides amounts in privacy mode, and is nothing without a deposit", async () => {
  const { container, unmount } = show(true);
  await screen.findByRole("group", { name: "Next deposit to mature" });
  expect(container.textContent).not.toContain("21,200");
  unmount();
  served = { ...PLAN, count: 0, next: null, periods: [] };
  const empty = show();
  await vi.waitFor(() => expect(fetch).toHaveBeenCalledTimes(2));
  expect(empty.container.textContent).toBe("");
});
