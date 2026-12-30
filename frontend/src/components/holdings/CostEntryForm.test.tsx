import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { components } from "../../api/schema";
import { CostEntryForm } from "./CostEntryForm";

type RecentEvent = components["schemas"]["RecentEventDto"];

const credit = {
  id: 7,
  event_type: "TRANSFER_IN",
  trade_date: "2026-03-10",
  account_label: "CDSL · B1",
  quantity: "100",
  amount: "0",
  fees: "0",
  currency: "INR",
  cost_known: false,
  acquired_known: false,
  gift_cost_suggestion: {
    amount: "100000.00",
    fees: "30.00",
    acquired_on: "2025-01-10",
    giver_account_label: "CDSL · A1",
    giver_pan: null,
    transfer_date: "2026-03-10",
  },
} as unknown as RecentEvent;

function renderForm(privacy: boolean, event = credit) {
  const onSubmit = vi.fn().mockResolvedValue(undefined);
  render(
    <CostEntryForm event={event} busy={false} privacy={privacy} onSubmit={onSubmit} onCancel={() => {}} />
  );
  return onSubmit;
}

describe("CostEntryForm giver's cost", () => {
  it("fills the giver's figures only when chosen and saves them only on Save", async () => {
    const onSubmit = renderForm(false);
    const cost = screen.getByLabelText<HTMLInputElement>(/Total cost/);
    expect(cost.value).toBe("");
    fireEvent.click(screen.getByRole("button", { name: "Use these" }));
    expect(cost.value).toBe("100000.00");
    expect(onSubmit).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Save cost & date" }));
    await waitFor(() =>
      expect(onSubmit).toHaveBeenCalledWith(
        expect.objectContaining({
          amount: "100000.00",
          fees: "30.00",
          cost_known: true,
          acquired_on: "2025-01-10",
        })
      )
    );
  });

  it("hides the giver's amounts in privacy mode", () => {
    renderForm(true);
    expect(screen.getByRole("button", { name: "Use these" })).toBeTruthy();
    expect(document.body.textContent).not.toMatch(/1,00,000/);
  });

  it("offers nothing without a suggestion", () => {
    renderForm(false, { ...credit, gift_cost_suggestion: null });
    expect(screen.queryByRole("button", { name: "Use these" })).toBeNull();
  });
});
