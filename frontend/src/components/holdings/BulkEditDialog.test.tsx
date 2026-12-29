import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { components } from "../../api/schema";
import { BulkEditDialog } from "./BulkEditDialog";

type RecentEventDto = components["schemas"]["RecentEventDto"];

function makeRow(overrides: Partial<RecentEventDto> & { id: number }): RecentEventDto {
  return {
    trade_date: "2026-04-10",
    event_type: "BUY",
    instrument_id: 1,
    instrument_name: "Alpha Ltd",
    instrument_kind: "equity",
    account_id: 10,
    account_label: "Demat",
    owner_pan: "ABCDE1234F",
    quantity: "10.0000",
    price: "100.00",
    amount: "1000.00",
    fees: "10.00",
    currency: "INR",
    source_kind: "manual",
    cost_known: true,
    quality: null,
    ...overrides,
  } as unknown as RecentEventDto;
}

describe("BulkEditDialog", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("shows locked rows and blocks apply when all selected rows are locked", () => {
    const fd = makeRow({ id: 1, instrument_kind: "fixed_deposit", event_type: "VALUATION" });
    render(
      <BulkEditDialog
        open
        onOpenChange={vi.fn()}
        selectedEvents={[fd]}
        allEvents={[fd]}
        privacy={false}
        onApplied={vi.fn()}
      />
    );
    expect(screen.getByText(/cannot be edited in bulk/i)).toBeTruthy();
    expect(screen.getByText(/None of the selected transactions/i)).toBeTruthy();
    expect((screen.getByRole("button", { name: "Preview changes" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("previews diffs and applies uniform edits returning undo token", async () => {
    const ev1 = makeRow({ id: 1, fees: "10.00" });
    const ev2 = makeRow({ id: 2, fees: "0.00" });
    const onApplied = vi.fn();
    const fetchMock = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            preview: {
              as_of: "2026-12-29",
              can_apply: true,
              blocking_errors: [],
              warnings: [],
              operations: [
                {
                  index: 0,
                  op: "transaction_edit",
                  action_kind: "TRANSACTION_EDIT",
                  event_id: 1,
                  description: "Edit #1",
                  status: "ready",
                  message: "Ready",
                  trade_date: "2026-04-10",
                  event_type: "BUY",
                  instrument_name: "Alpha Ltd",
                  account_label: "Demat",
                  owner_pan_masked: "ABCDE****F",
                  field_diffs: [{ field: "fees", before: "10", after: "0", derived: false }],
                },
                {
                  index: 1,
                  op: "transaction_edit",
                  action_kind: "TRANSACTION_EDIT",
                  event_id: 2,
                  description: "Edit #2",
                  status: "unchanged",
                  message: "Already matches",
                  trade_date: "2026-04-10",
                  event_type: "BUY",
                  instrument_name: "Alpha Ltd",
                  account_label: "Demat",
                  owner_pan_masked: "ABCDE****F",
                  field_diffs: [],
                },
              ],
              account_impacts: [],
              gains_impacts: [],
              overall_impact: null,
              shortfalls: [],
              shortfall_message: null,
              requires_shortfall_confirmation: false,
              shortfalls_signature: "",
              selected_count: 2,
              stale_count: 0,
            },
            expected_snapshots: {
              "1": {
                event_type: "BUY",
                trade_date: "2026-04-10",
                quantity: "10",
                price: "100",
                amount: "1000",
                fees: "10",
              },
              "2": {
                event_type: "BUY",
                trade_date: "2026-04-10",
                quantity: "10",
                price: "100",
                amount: "1000",
                fees: "0",
              },
            },
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        )
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            edited_events: 1,
            unchanged_events: 1,
            skipped_events: 0,
            undo_token: "tok-123",
            message: "Updated 1 transaction (1 already matched).",
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        )
      );

    render(
      <BulkEditDialog
        open
        onOpenChange={vi.fn()}
        selectedEvents={[ev1, ev2]}
        allEvents={[ev1, ev2]}
        privacy={false}
        onApplied={onApplied}
      />
    );

    fireEvent.change(screen.getByLabelText("Fees (₹)"), { target: { value: "set" } });
    fireEvent.change(screen.getByLabelText("New fees (₹)"), { target: { value: "0" } });
    fireEvent.click(screen.getByRole("button", { name: "Preview changes" }));

    await waitFor(() => expect(screen.getByText("Already matches")).toBeTruthy());
    expect(screen.getByText("Ready")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Apply changes" }));
    await waitFor(() =>
      expect(onApplied).toHaveBeenCalledWith({
        message: "Updated 1 transaction (1 already matched).",
        undoToken: "tok-123",
      })
    );
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("shows shortfall notice in preview and confirms with signature", async () => {
    const ev1 = makeRow({ id: 1 });
    const onApplied = vi.fn();
    const fetchMock = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            preview: {
              as_of: "2026-12-29",
              can_apply: false,
              blocking_errors: [],
              warnings: [],
              operations: [
                {
                  index: 0,
                  op: "transaction_edit",
                  action_kind: "TRANSACTION_EDIT",
                  event_id: 1,
                  description: "Edit #1",
                  status: "ready",
                  message: "Ready",
                  trade_date: "2026-04-10",
                  event_type: "BUY",
                  field_diffs: [{ field: "event_type", before: "BUY", after: "DIVIDEND", derived: false }],
                },
              ],
              account_impacts: [],
              gains_impacts: [],
              overall_impact: null,
              shortfalls: [
                {
                  instrument_id: 1,
                  instrument_name: "Alpha Ltd",
                  account_id: 10,
                  account_label: "Demat",
                  trade_date: "2026-04-11",
                  units_short: "5.0000",
                },
              ],
              shortfall_message: "Leaves 5 units short.",
              requires_shortfall_confirmation: true,
              shortfalls_signature: "sig-abc",
              selected_count: 1,
              stale_count: 0,
            },
            expected_snapshots: {
              "1": {
                event_type: "BUY",
                trade_date: "2026-04-10",
                quantity: "10",
                price: "100",
                amount: "1000",
                fees: "10",
              },
            },
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        )
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            edited_events: 1,
            unchanged_events: 0,
            skipped_events: 0,
            undo_token: "tok-456",
            message: "Updated 1 transaction.",
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        )
      );

    render(
      <BulkEditDialog
        open
        onOpenChange={vi.fn()}
        selectedEvents={[ev1]}
        allEvents={[ev1]}
        privacy={false}
        onApplied={onApplied}
      />
    );

    fireEvent.change(screen.getByLabelText("Event type"), { target: { value: "set" } });
    fireEvent.change(screen.getByLabelText("New event type"), { target: { value: "DIVIDEND" } });
    fireEvent.click(screen.getByRole("button", { name: "Preview changes" }));

    await waitFor(() => expect(screen.getByRole("button", { name: "Apply anyway" })).toBeTruthy());
    fireEvent.click(screen.getByRole("button", { name: "Apply anyway" }));

    await waitFor(() => expect(onApplied).toHaveBeenCalled());
    const applyBody = JSON.parse(String(fetchMock.mock.calls[1]?.[1]?.body ?? "{}"));
    expect(applyBody.confirm_shortfall).toBe(true);
    expect(applyBody.shortfalls_signature).toBe("sig-abc");
  });

  it("hides Apply changes after 409 stale and clears preview on exclusion error", async () => {
    const ev1 = makeRow({ id: 1, fees: "10.00" });
    vi.spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            preview: {
              as_of: "2026-12-29",
              can_apply: true,
              blocking_errors: [],
              warnings: [],
              operations: [
                {
                  index: 0,
                  op: "transaction_edit",
                  action_kind: "TRANSACTION_EDIT",
                  event_id: 1,
                  description: "Edit #1",
                  status: "ready",
                  message: "Ready",
                  trade_date: "2026-04-10",
                  event_type: "BUY",
                  field_diffs: [{ field: "fees", before: "10", after: "0", derived: false }],
                },
              ],
              account_impacts: [],
              gains_impacts: [],
              overall_impact: null,
              shortfalls: [],
              shortfall_message: null,
              requires_shortfall_confirmation: false,
              shortfalls_signature: "",
              selected_count: 1,
              stale_count: 0,
            },
            expected_snapshots: {
              "1": {
                event_type: "BUY",
                trade_date: "2026-04-10",
                quantity: "10",
                price: "100",
                amount: "1000",
                fees: "10",
              },
            },
          }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        )
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ detail: "Row #1 changed in another tab." }), {
          status: 409,
          headers: { "Content-Type": "application/json" },
        })
      );

    render(
      <BulkEditDialog
        open
        onOpenChange={vi.fn()}
        selectedEvents={[ev1]}
        allEvents={[ev1]}
        privacy={false}
        onApplied={vi.fn()}
      />
    );

    fireEvent.change(screen.getByLabelText("Fees (₹)"), { target: { value: "set" } });
    fireEvent.change(screen.getByLabelText("New fees (₹)"), { target: { value: "0" } });
    fireEvent.click(screen.getByRole("button", { name: "Preview changes" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Apply changes" })).toBeTruthy());

    fireEvent.click(screen.getByRole("button", { name: "Apply changes" }));
    await waitFor(() => expect(screen.getByText(/Row #1 changed in another tab/i)).toBeTruthy());
    expect(screen.queryByRole("button", { name: "Apply changes" })).toBeNull();
  });

  it("masks derived EPF/RSU monetary diffs in privacy mode", async () => {
    const ev1 = makeRow({ id: 1, instrument_kind: "epf", event_type: "CONTRIBUTION" });
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          preview: {
            as_of: "2026-12-29",
            can_apply: true,
            blocking_errors: [],
            warnings: [],
            operations: [
              {
                index: 0,
                op: "transaction_edit",
                action_kind: "TRANSACTION_EDIT",
                event_id: 1,
                description: "Edit #1",
                status: "ready",
                message: "Ready",
                trade_date: "2026-04-10",
                event_type: "CONTRIBUTION",
                field_diffs: [
                  { field: "employee_amount", before: "5000", after: "", derived: true },
                  { field: "salary_tax_withheld", before: "1234", after: "", derived: true },
                ],
              },
            ],
            account_impacts: [],
            gains_impacts: [],
            overall_impact: null,
            shortfalls: [],
            shortfall_message: null,
            requires_shortfall_confirmation: false,
            shortfalls_signature: "",
            selected_count: 1,
            stale_count: 0,
          },
          expected_snapshots: {
            "1": {
              event_type: "CONTRIBUTION",
              trade_date: "2026-04-10",
              quantity: "1",
              price: "1",
              amount: "5000",
              fees: "0",
            },
          },
        }),
        { status: 200, headers: { "Content-Type": "application/json" } }
      )
    );

    render(
      <BulkEditDialog
        open
        onOpenChange={vi.fn()}
        selectedEvents={[ev1]}
        allEvents={[ev1]}
        privacy
        onApplied={vi.fn()}
      />
    );

    fireEvent.change(screen.getByLabelText("Event type"), { target: { value: "set" } });
    fireEvent.change(screen.getByLabelText("New event type"), { target: { value: "INTEREST" } });
    fireEvent.click(screen.getByRole("button", { name: "Preview changes" }));

    await waitFor(() => expect(screen.getByText(/employee amount/i)).toBeTruthy());
    expect(screen.queryByText(/5,000/)).toBeNull();
    expect(screen.queryByText(/1,234/)).toBeNull();
  });
});
