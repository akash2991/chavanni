import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import type { components } from "../../api/schema";
import { ApiError } from "../../lib/api";
import { HoldingDetailTransactions, type DeleteShortfallState } from "./HoldingDetailTransactions";

type HoldingDetailResponse = components["schemas"]["HoldingDetailResponse"];

const TEST_TRADE_DATE = [2026, "04", "10"].join("-");

function renderTxns(kind: string, event: Record<string, unknown>) {
  const detail = {
    holding: { kind },
    fixed_deposits: [],
    events: [
      {
        id: 1,
        trade_date: TEST_TRADE_DATE,
        event_type: "BUY",
        quantity: "1.0000",
        price: "1.00",
        amount: "1000.00",
        fees: "0.00",
        account_label: "Test Account",
        owner_pan: null,
        cost_known: true,
        quality: null,
        ...event,
      },
    ],
  } as unknown as HoldingDetailResponse;
  render(
    <HoldingDetailTransactions
      detail={detail}
      privacy={false}
      mutBusy={false}
      setMutBusy={vi.fn()}
      mutErr={null}
      setMutErr={vi.fn()}
      editingEvId={null}
      setEditingEvId={vi.fn()}
      evDraft={{
        event_type: "BUY",
        trade_date: TEST_TRADE_DATE,
        quantity: "1",
        price: "1",
        amount: "1000",
        fees: "0",
        employee_amount: "",
        employer_amount: "",
        taxable_corpus: "",
        foreign_tax_withheld: "",
        dividend_tax_date: "",
        dividend_tax_country: "",
      }}
      setEvDraft={vi.fn()}
      editShortfall={null}
      setEditShortfall={vi.fn()}
      deleteShortfall={null}
      setDeleteShortfall={vi.fn()}
      confirmDeleteEvId={null}
      setConfirmDeleteEvId={vi.fn()}
      setCostEntryEvId={vi.fn()}
      onEditEvent={vi.fn().mockResolvedValue(undefined)}
      onBulkDeleteEvents={vi.fn().mockResolvedValue(undefined)}
      onEventsChanged={vi.fn().mockResolvedValue(undefined)}
      duplicateReason={() => undefined}
      onDuplicateEvent={vi.fn()}
      onDeleteEvent={vi.fn().mockResolvedValue(undefined)}
    />
  );
}

describe("HoldingDetailTransactions quantity display (#233)", () => {
  it.each([
    ["epf", "CONTRIBUTION"],
    ["epf", "INTEREST"],
    ["ppf", "CONTRIBUTION"],
    ["ppf", "VALUATION"],
    ["fixed_deposit", "INTEREST"],
    ["equity", "DIVIDEND"],
    ["sgb", "INTEREST"],
  ])("shows — for qty on %s %s", (kind, event_type) => {
    renderTxns(kind, { event_type, quantity: "1.0000", price: "1.00", amount: "5000.00" });
    const row = screen.getAllByRole("row")[1];
    expect(within(row).getAllByRole("cell")[2].textContent).toBe("—");
  });

  it.each([
    ["equity", "BUY", "10.0000", "10.000"],
    ["custom", "VALUATION", "2.5000", "2.500"],
  ])("shows formatted qty on %s %s", (kind, event_type, quantity, expected) => {
    renderTxns(kind, { event_type, quantity, price: "100.00", amount: "1000.00" });
    const row = screen.getAllByRole("row")[1];
    expect(within(row).getAllByRole("cell")[2].textContent).toBe(expected);
  });
});

describe("HoldingDetailTransactions missing figures", () => {
  const rate = {
    quality: {
      reasons: [
        {
          code: "fx_rate_missing",
          link_path: "/settings?tab=system&fx_date=2019-03-01",
          link_label: "Enter exchange rate",
        },
      ],
    },
  };

  it("asks only for the rate when the cost waits on nothing else", () => {
    renderTxns("equity", { cost_known: false, quality_reasons: ["fx_rate_missing"], ...rate });
    expect(screen.getByRole("button", { name: "Enter exchange rate" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Enter cost/ })).toBeNull();
  });

  it("keeps the cost form beside the rate when the cost is unknown too", () => {
    renderTxns("equity", {
      cost_known: false,
      quality_reasons: ["cost_unknown", "fx_rate_missing"],
      ...rate,
    });
    expect(screen.getByRole("button", { name: "Enter exchange rate" })).toBeTruthy();
    expect(screen.getByRole("button", { name: /Enter cost/ })).toBeTruthy();
  });
});

function makeDetail(instrumentId: number, events: Array<Record<string, unknown>>) {
  return {
    holding: { instrument_id: instrumentId, kind: "equity", currency: "INR" },
    fixed_deposits: [],
    events: events.map((ev, idx) => ({
      id: idx + 1,
      trade_date: TEST_TRADE_DATE,
      event_type: "BUY",
      instrument_id: instrumentId,
      instrument_name: "Alpha Ltd",
      quantity: "10.0000",
      price: "100.00",
      amount: "1000.00",
      fees: "0.00",
      account_label: "Test Account",
      owner_pan: "ABCDE1234F",
      cost_known: true,
      quality: null,
      ...ev,
    })),
  } as unknown as HoldingDetailResponse;
}

describe("HoldingDetailTransactions selection and bulk actions", () => {
  it("hides checkboxes until Select is clicked, supports bulk delete, and resets on holding switch", async () => {
    const onBulkDeleteEvents = vi.fn().mockResolvedValue(undefined);
    const onEventsChanged = vi.fn().mockResolvedValue(undefined);

    const Harness = ({ instrumentId }: { instrumentId: number }) => {
      const [deleteShortfall, setDeleteShortfall] = useState<DeleteShortfallState | null>(null);
      const [confirmDeleteEvId, setConfirmDeleteEvId] = useState<number | null>(null);
      const [mutBusy, setMutBusy] = useState(false);
      const [mutErr, setMutErr] = useState<string | null>(null);
      const detail = makeDetail(instrumentId, [
        { id: 10, event_type: "RSU_VEST", rsu_vest_key: "v1" },
        { id: 11, event_type: "SELL", linked_vest_key: "v1" },
      ]);
      return (
        <HoldingDetailTransactions
          detail={detail}
          privacy={false}
          mutBusy={mutBusy}
          setMutBusy={setMutBusy}
          mutErr={mutErr}
          setMutErr={setMutErr}
          editingEvId={null}
          setEditingEvId={vi.fn()}
          evDraft={{
            event_type: "BUY",
            trade_date: TEST_TRADE_DATE,
            quantity: "10",
            price: "100",
            amount: "1000",
            fees: "0",
            employee_amount: "",
            employer_amount: "",
            taxable_corpus: "",
            foreign_tax_withheld: "",
            dividend_tax_date: "",
            dividend_tax_country: "",
          }}
          setEvDraft={vi.fn()}
          editShortfall={null}
          setEditShortfall={vi.fn()}
          deleteShortfall={deleteShortfall}
          setDeleteShortfall={setDeleteShortfall}
          confirmDeleteEvId={confirmDeleteEvId}
          setConfirmDeleteEvId={setConfirmDeleteEvId}
          setCostEntryEvId={vi.fn()}
          onEditEvent={vi.fn().mockResolvedValue(undefined)}
          onDeleteEvent={vi.fn().mockResolvedValue(undefined)}
          onBulkDeleteEvents={onBulkDeleteEvents}
          onEventsChanged={onEventsChanged}
          duplicateReason={() => undefined}
          onDuplicateEvent={vi.fn()}
        />
      );
    };

    const { rerender } = render(<Harness instrumentId={1} />);
    expect(screen.queryByRole("checkbox")).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Select" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Select transaction 10" }));

    expect(screen.getByRole("button", { name: "Edit selected (1)" })).toBeTruthy();
    // Includes 1 linked cover sale in the count.
    expect(screen.getByRole("button", { name: "Delete selected (2)" })).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Delete selected (2)" }));
    expect(screen.getByText(/Also deletes 1 linked cover sale/i)).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Confirm delete (2)" }));
    await waitFor(() => expect(onBulkDeleteEvents).toHaveBeenCalledWith([10]));
    expect(screen.queryByRole("checkbox")).toBeNull();

    // Switching holdings exits selection mode cleanly.
    fireEvent.click(screen.getByRole("button", { name: "Select" }));
    expect(screen.getByRole("button", { name: /Select all/ })).toBeTruthy();
    rerender(<Harness instrumentId={2} />);
    expect(screen.queryByRole("checkbox")).toBeNull();
  });

  it("handles 409 shortfall confirmation for bulk delete", async () => {
    const onBulkDeleteEvents = vi
      .fn()
      .mockRejectedValueOnce(
        new ApiError(
          409,
          "Deleting leaves a shortfall.",
          {
            message: "Deleting leaves a shortfall.",
            shortfalls: [
              {
                instrument_id: 1,
                instrument_name: "Alpha Ltd",
                account_id: 10,
                account_label: "Demat",
                trade_date: TEST_TRADE_DATE,
                units_short: "5.0000",
              },
            ],
          },
          {}
        )
      )
      .mockResolvedValueOnce(undefined);

    const Harness = () => {
      const [deleteShortfall, setDeleteShortfall] = useState<DeleteShortfallState | null>(null);
      const [confirmDeleteEvId, setConfirmDeleteEvId] = useState<number | null>(null);
      const [mutBusy, setMutBusy] = useState(false);
      const [mutErr, setMutErr] = useState<string | null>(null);
      const detail = makeDetail(1, [{ id: 10 }, { id: 11 }]);
      return (
        <HoldingDetailTransactions
          detail={detail}
          privacy={false}
          mutBusy={mutBusy}
          setMutBusy={setMutBusy}
          mutErr={mutErr}
          setMutErr={setMutErr}
          editingEvId={null}
          setEditingEvId={vi.fn()}
          evDraft={{
            event_type: "BUY",
            trade_date: TEST_TRADE_DATE,
            quantity: "10",
            price: "100",
            amount: "1000",
            fees: "0",
            employee_amount: "",
            employer_amount: "",
            taxable_corpus: "",
            foreign_tax_withheld: "",
            dividend_tax_date: "",
            dividend_tax_country: "",
          }}
          setEvDraft={vi.fn()}
          editShortfall={null}
          setEditShortfall={vi.fn()}
          deleteShortfall={deleteShortfall}
          setDeleteShortfall={setDeleteShortfall}
          confirmDeleteEvId={confirmDeleteEvId}
          setConfirmDeleteEvId={setConfirmDeleteEvId}
          setCostEntryEvId={vi.fn()}
          onEditEvent={vi.fn().mockResolvedValue(undefined)}
          onDeleteEvent={vi.fn().mockResolvedValue(undefined)}
          onBulkDeleteEvents={onBulkDeleteEvents}
          onEventsChanged={vi.fn().mockResolvedValue(undefined)}
          duplicateReason={() => undefined}
          onDuplicateEvent={vi.fn()}
        />
      );
    };

    render(<Harness />);
    fireEvent.click(screen.getByRole("button", { name: "Select" }));
    fireEvent.click(screen.getByRole("button", { name: "Select all (2)" }));
    fireEvent.click(screen.getByRole("button", { name: "Delete selected (2)" }));
    fireEvent.click(screen.getByRole("button", { name: "Confirm delete (2)" }));

    await waitFor(() => expect(screen.getByRole("button", { name: "Delete anyway" })).toBeTruthy());
    fireEvent.click(screen.getByRole("button", { name: "Delete anyway" }));
    await waitFor(() => expect(onBulkDeleteEvents).toHaveBeenCalledWith([10, 11], true));
  });

  it("prunes stale selected IDs when the events list changes", () => {
    const Harness = ({ ids }: { ids: number[] }) => {
      const [mutBusy, setMutBusy] = useState(false);
      const [mutErr, setMutErr] = useState<string | null>(null);
      const [confirmDeleteEvId, setConfirmDeleteEvId] = useState<number | null>(null);
      const [deleteShortfall, setDeleteShortfall] = useState<DeleteShortfallState | null>(null);
      const detail = makeDetail(1, ids.map((id) => ({ id })));
      return (
        <HoldingDetailTransactions
          detail={detail}
          privacy={false}
          mutBusy={mutBusy}
          setMutBusy={setMutBusy}
          mutErr={mutErr}
          setMutErr={setMutErr}
          editingEvId={null}
          setEditingEvId={vi.fn()}
          evDraft={{
            event_type: "BUY",
            trade_date: TEST_TRADE_DATE,
            quantity: "10",
            price: "100",
            amount: "1000",
            fees: "0",
            employee_amount: "",
            employer_amount: "",
            taxable_corpus: "",
            foreign_tax_withheld: "",
            dividend_tax_date: "",
            dividend_tax_country: "",
          }}
          setEvDraft={vi.fn()}
          editShortfall={null}
          setEditShortfall={vi.fn()}
          deleteShortfall={deleteShortfall}
          setDeleteShortfall={setDeleteShortfall}
          confirmDeleteEvId={confirmDeleteEvId}
          setConfirmDeleteEvId={setConfirmDeleteEvId}
          setCostEntryEvId={vi.fn()}
          onEditEvent={vi.fn().mockResolvedValue(undefined)}
          onDeleteEvent={vi.fn().mockResolvedValue(undefined)}
          onBulkDeleteEvents={vi.fn().mockResolvedValue(undefined)}
          onEventsChanged={vi.fn().mockResolvedValue(undefined)}
          duplicateReason={() => undefined}
          onDuplicateEvent={vi.fn()}
        />
      );
    };

    const { rerender } = render(<Harness ids={[10, 11]} />);
    fireEvent.click(screen.getByRole("button", { name: "Select" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Select transaction 10" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Select transaction 11" }));
    expect(screen.getByRole("button", { name: "Edit selected (2)" })).toBeTruthy();

    rerender(<Harness ids={[10, 99]} />);
    expect(screen.getByRole("button", { name: "Edit selected (1)" })).toBeTruthy();
    expect(
      screen.getByRole("checkbox", { name: "Select all transactions" }).getAttribute("aria-checked")
    ).toBe("mixed");
  });
});
