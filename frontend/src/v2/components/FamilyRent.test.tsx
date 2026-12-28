import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { components } from "../../api/schema";
import { FamilyRent } from "./FamilyRent";

type Answer = components["schemas"]["FamilyRentResponse"];

const PAIR = { payer_id: "asha", payer_label: "Asha", receiver_id: "ravi", receiver_label: "Ravi" };
const RENT: Answer = {
  years: [
    { ...PAIR, fy: "2025-26", amount: "45000.00", count: 2, paid_months: ["2025-04", "2025-05"], unpaid_months: ["2025-06"], unknown_months: ["2025-07"] },
    { ...PAIR, fy: "2024-25", amount: null, count: 0, paid_months: [], unpaid_months: [], unknown_months: ["2025-03"] },
  ],
  people: [
    { fy: "2025-26", owner_id: "asha", owner_label: "Asha", paid: "45000.00", received: "0.00" },
    { fy: "2025-26", owner_id: "ravi", owner_label: "Ravi", paid: "0.00", received: "45000.00" },
  ],
  rules: [{ ...PAIR, start: "2025-04-01", end: null, amount: "15000.00" }],
};

function serve(body: object) {
  const mock = vi.fn((url: string, _init?: RequestInit) =>
    Promise.resolve(new Response(JSON.stringify(String(url).endsWith("/remove") ? { changed: 2, undo: "t" } : body)))
  );
  vi.stubGlobal("fetch", mock);
  return mock;
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("FamilyRent", () => {
  it("is short, and names the months without a payment when opened", async () => {
    serve(RENT);
    const { container } = render(<FamilyRent owner="" year="" privacy={false} />);
    expect(await screen.findByText(/Asha/)).toBeTruthy();
    expect(container.textContent).toContain("Ravi received ₹45,000");
    expect(container.textContent).not.toContain("No payment in");
    fireEvent.click(screen.getByRole("button", { name: "Show details" }));
    expect(screen.getByText("No payment in Jun 2025")).toBeTruthy();
    expect(screen.getByText("Not known, as a bank statement is missing: Jul 2025")).toBeTruthy();
    expect(screen.getByRole("list", { name: "Rent by financial year" }).textContent).toContain("—");
  });

  it("removes a rule and offers to undo it", async () => {
    const mock = serve(RENT);
    render(<FamilyRent owner="" year="" privacy={false} />);
    fireEvent.click(await screen.findByRole("button", { name: "Show details" }));
    fireEvent.click(screen.getByRole("button", { name: /Remove the rule from Asha to Ravi/ }));
    expect(await screen.findByRole("button", { name: "Undo" })).toBeTruthy();
    const call = mock.mock.calls.find(([url]) => url === "/api/bank/family-rent/rules/remove");
    expect(JSON.parse(String(call?.[1]?.body))).toEqual({ payer_id: "asha", receiver_id: "ravi", start: "2025-04-01" });
  });

  it("hides amounts in privacy mode, and takes no room without any rent", async () => {
    serve(RENT);
    const { container } = render(<FamilyRent owner="" year="" privacy />);
    fireEvent.click(await screen.findByRole("button", { name: "Show details" }));
    expect(container.textContent).not.toMatch(/45,000|15,000/);
    cleanup();
    const mock = serve({ years: [], people: [], rules: [] });
    const empty = render(<FamilyRent owner="ravi" year="" privacy={false} />);
    await waitFor(() => expect(mock).toHaveBeenCalled());
    expect(empty.container.textContent).toBe("");
  });
});
