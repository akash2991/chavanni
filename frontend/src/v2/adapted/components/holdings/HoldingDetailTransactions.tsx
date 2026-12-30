import { Copy, Pencil, Trash2 } from "../../../../components/ui/icons";
import React, { useEffect, useMemo, useState } from "react";
import type { components } from "../../../../api/schema";
import { ApiError, apiJson, type Shortfall } from "../../../../lib/api";
import { eventFormValues, type EventEditPayload, type EventFormValues } from "../../../../lib/eventEdit";
import {
  bulkDeleteSuccessMessage,
  selectionDeleteExpansion,
  singleDeleteConfirmPrompt,
  singleDeleteSuccessMessage,
} from "../../../../lib/eventSelection";
import {
  eventEditDisabledReason,
  hidesEventUnitsAndPrice,
  isFdSnapshot,
  needsCostOrDate,
  showsEventAmount,
} from "../../../../lib/holdingsPanel";
import { EnterRateButton } from "../../../../components/common/EnterRateButton";
import { QualityBadge } from "../../../../components/common/QualityBadge";
import { ShortfallNotice } from "../../../../components/common/ShortfallNotice";
import { Money } from "../../../../components/money/Money";
import { accountNameWithOwner } from "../../../../lib/pan";
import { BulkEditDialog } from "../../../../components/holdings/BulkEditDialog";
import { HoldingEventEditForm } from "../../../../components/holdings/HoldingEventEditForm";
import { OriginalFileButton } from "../../../components/sources/OriginalFile";
import { Button, Callout, Checkbox, IconButton } from "../../../../components/ui";
import { formatUnits } from "../../../../lib/units";
import { eventTypeLabel } from "../../../../lib/labels";

type HoldingDetailResponse = components["schemas"]["HoldingDetailResponse"];
type RecentEventDto = components["schemas"]["RecentEventDto"];

export interface DeleteShortfallState {
  shortfalls: Shortfall[];
  message: string;
  eventIds: number[];
  isBulk?: boolean;
}

export const HoldingDetailTransactions: React.FC<{
  detail: HoldingDetailResponse;
  privacy: boolean;
  mutBusy: boolean;
  setMutBusy: React.Dispatch<React.SetStateAction<boolean>>;
  mutErr: string | null;
  setMutErr: React.Dispatch<React.SetStateAction<string | null>>;
  editingEvId: number | null;
  setEditingEvId: React.Dispatch<React.SetStateAction<number | null>>;
  evDraft: EventFormValues;
  setEvDraft: React.Dispatch<React.SetStateAction<EventFormValues>>;
  editShortfall: {
    shortfalls: Shortfall[];
    message: string;
    eventId: number;
  } | null;
  setEditShortfall: React.Dispatch<React.SetStateAction<{
    shortfalls: Shortfall[];
    message: string;
    eventId: number;
  } | null>>;
  deleteShortfall: DeleteShortfallState | null;
  setDeleteShortfall: React.Dispatch<React.SetStateAction<DeleteShortfallState | null>>;
  confirmDeleteEvId: number | null;
  setConfirmDeleteEvId: React.Dispatch<React.SetStateAction<number | null>>;
  setCostEntryEvId: React.Dispatch<React.SetStateAction<number | null>>;
  onEditEvent: (eventId: number, payload: EventEditPayload) => Promise<void>;
  onDeleteEvent: (eventId: number, confirmShortfall?: boolean) => Promise<void>;
  onBulkDeleteEvents: (eventIds: number[], confirmShortfall?: boolean) => Promise<void>;
  onEventsChanged: () => Promise<void>;
  /** Why this row can't be duplicated, or undefined when it can. */
  duplicateReason: (ev: RecentEventDto) => string | undefined;
  onDuplicateEvent: (ev: RecentEventDto) => void;
}> = ({
  detail,
  privacy,
  mutBusy,
  setMutBusy,
  mutErr,
  setMutErr,
  editingEvId,
  setEditingEvId,
  evDraft,
  setEvDraft,
  editShortfall,
  setEditShortfall,
  deleteShortfall,
  setDeleteShortfall,
  confirmDeleteEvId,
  setConfirmDeleteEvId,
  setCostEntryEvId,
  onEditEvent,
  onDeleteEvent,
  onBulkDeleteEvents,
  onEventsChanged,
  duplicateReason,
  onDuplicateEvent,
}) => {
  const [selecting, setSelecting] = useState(false);
  const [selectedIds, setSelectedIds] = useState<Set<number>>(() => new Set());
  const [confirmBulkDelete, setConfirmBulkDelete] = useState(false);
  const [bulkEditOpen, setBulkEditOpen] = useState(false);
  const [bulkMsg, setBulkMsg] = useState<string | null>(null);
  const [bulkUndoToken, setBulkUndoToken] = useState<string | null>(null);

  useEffect(() => {
    setSelecting(false);
    setSelectedIds(new Set());
    setConfirmBulkDelete(false);
    setBulkEditOpen(false);
    setBulkMsg(null);
    setBulkUndoToken(null);
  }, [detail.holding.instrument_id]);

  // Drop IDs that vanished after a single edit or expanded delete (e.g. linked cover sales).
  useEffect(() => {
    const liveIds = new Set(detail.events.map((e) => e.id));
    setSelectedIds((prev) => {
      if (prev.size === 0) return prev;
      let changed = false;
      const next = new Set<number>();
      for (const id of prev) {
        if (liveIds.has(id)) next.add(id);
        else changed = true;
      }
      return changed ? next : prev;
    });
  }, [detail.events]);

  const normalizedEvents = useMemo(
    () =>
      detail.events.map((ev) => ({
        ...ev,
        instrument_kind: ev.instrument_kind ?? detail.holding.kind,
        currency: ev.currency || detail.holding.currency || "INR",
      })),
    [detail.events, detail.holding.kind, detail.holding.currency]
  );

  const selectedEvents = useMemo(
    () => normalizedEvents.filter((ev) => selectedIds.has(ev.id)),
    [normalizedEvents, selectedIds]
  );

  const deleteExpansion = useMemo(
    () => selectionDeleteExpansion(normalizedEvents, selectedIds),
    [normalizedEvents, selectedIds]
  );

  const allSelected =
    detail.events.length > 0 && selectedIds.size === detail.events.length;
  const someSelected = selectedIds.size > 0 && !allSelected;

  function exitSelection() {
    setSelecting(false);
    setSelectedIds(new Set());
    setConfirmBulkDelete(false);
  }

  return (
          <div className="space-y-1.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="font-semibold text-base">
                {detail.fixed_deposits?.some((deposit) => deposit.tracking === "summary")
                  ? "Balance snapshots" : "Transactions"} ({detail.events.length})
              </h3>
              {detail.events.length > 0 && (
                <Button
                  size="sm"
                  onClick={() => {
                    if (selecting) {
                      exitSelection();
                    } else {
                      setConfirmDeleteEvId(null);
                      setEditingEvId(null);
                      setBulkMsg(null);
                      setBulkUndoToken(null);
                      setSelecting(true);
                    }
                  }}
                >
                  {selecting ? "Done" : "Select"}
                </Button>
              )}
            </div>
            {bulkMsg && (
              <div role="status">
                <Callout
                  tone="success"
                  action={
                    bulkUndoToken && (
                      <Button
                        size="sm"
                        disabled={mutBusy}
                        onClick={async () => {
                          setMutBusy(true);
                          setMutErr(null);
                          try {
                            const res = await apiJson<components["schemas"]["BulkEditUndoResponse"]>(
                              "/api/events/bulk-edit/undo",
                              {
                                method: "POST",
                                headers: { "Content-Type": "application/json" },
                                body: JSON.stringify({ undo_token: bulkUndoToken }),
                              }
                            );
                            setBulkUndoToken(null);
                            setBulkMsg(res.message);
                            await onEventsChanged();
                          } catch (err) {
                            if (err instanceof ApiError && err.status === 404) {
                              setBulkUndoToken(null);
                            }
                            setMutErr(
                              err instanceof Error ? err.message : "Could not undo bulk edit"
                            );
                          } finally {
                            setMutBusy(false);
                          }
                        }}
                      >
                        Undo
                      </Button>
                    )
                  }
                >
                  {bulkMsg}
                </Callout>
              </div>
            )}
            {mutErr && (
              <Callout tone="error">{mutErr}</Callout>
            )}
            {selecting && (
              <div className="flex flex-wrap items-center gap-1.5 rounded-box border border-rule bg-surface-sunken px-2.5 py-2 text-xs">
                <Button
                  size="sm"
                  onClick={() => {
                    setConfirmBulkDelete(false);
                    setSelectedIds(new Set(detail.events.map((e) => e.id)));
                  }}
                >
                  Select all ({detail.events.length})
                </Button>
                {selectedIds.size > 0 && (
                  <>
                    <Button
                      size="sm"
                      onClick={() => {
                        setConfirmBulkDelete(false);
                        setSelectedIds(new Set());
                      }}
                    >
                      Clear
                    </Button>
                    {!confirmBulkDelete ? (
                      <>
                        <Button
                          size="sm"
                          icon={<Pencil />}
                          onClick={() => {
                            setMutErr(null);
                            setBulkEditOpen(true);
                          }}
                        >
                          Edit selected ({selectedIds.size})
                        </Button>
                        <Button
                          variant="danger-quiet"
                          size="sm"
                          icon={<Trash2 />}
                          onClick={() => setConfirmBulkDelete(true)}
                        >
                          Delete selected ({selectedIds.size + deleteExpansion.linkedCoverCount})
                        </Button>
                      </>
                    ) : (
                      <span className="inline-flex flex-wrap items-center gap-1.5">
                        {deleteExpansion.hasSchemeChange && (
                          <span className="font-semibold text-warning">
                            Includes NPS scheme changes: all rows of each change will be deleted.
                          </span>
                        )}
                        {deleteExpansion.linkedCoverCount > 0 && (
                          <span className="font-semibold text-warning">
                            Also deletes {deleteExpansion.linkedCoverCount} linked cover sale
                            {deleteExpansion.linkedCoverCount === 1 ? "" : "s"}.
                          </span>
                        )}
                        <Button
                          variant="danger"
                          size="sm"
                          disabled={mutBusy}
                          onClick={async () => {
                            setMutBusy(true);
                            setMutErr(null);
                            setDeleteShortfall(null);
                            setBulkUndoToken(null);
                            try {
                              const ids = Array.from(selectedIds);
                              await onBulkDeleteEvents(ids);
                              setBulkMsg(bulkDeleteSuccessMessage(ids.length, deleteExpansion));
                              exitSelection();
                            } catch (err) {
                              if (
                                err instanceof ApiError &&
                                err.status === 409 &&
                                err.shortfalls.length > 0
                              ) {
                                setConfirmBulkDelete(false);
                                setDeleteShortfall({
                                  shortfalls: err.shortfalls,
                                  message: err.message,
                                  eventIds: Array.from(selectedIds),
                                  isBulk: true,
                                });
                              } else {
                                setMutErr(
                                  err instanceof Error
                                    ? err.message
                                    : "Failed to delete selected transactions"
                                );
                              }
                            } finally {
                              setMutBusy(false);
                            }
                          }}
                        >
                          {mutBusy
                            ? "Deleting…"
                            : `Confirm delete (${selectedIds.size + deleteExpansion.linkedCoverCount})`}
                        </Button>
                        <Button size="sm" onClick={() => setConfirmBulkDelete(false)}>
                          Cancel
                        </Button>
                      </span>
                    )}
                  </>
                )}
              </div>
            )}
            {deleteShortfall && (
              <ShortfallNotice
                shortfalls={deleteShortfall.shortfalls}
                message={deleteShortfall.message}
                busy={mutBusy}
                confirmLabel="Delete anyway"
                onConfirm={async () => {
                  setMutBusy(true);
                  setMutErr(null);
                  setBulkUndoToken(null);
                  try {
                    if (deleteShortfall.isBulk || deleteShortfall.eventIds.length > 1) {
                      await onBulkDeleteEvents(deleteShortfall.eventIds, true);
                      setBulkMsg(
                        bulkDeleteSuccessMessage(
                          deleteShortfall.eventIds.length,
                          selectionDeleteExpansion(
                            normalizedEvents,
                            new Set(deleteShortfall.eventIds)
                          )
                        )
                      );
                      exitSelection();
                    } else {
                      const targetId = deleteShortfall.eventIds[0];
                      await onDeleteEvent(targetId, true);
                      const ev = normalizedEvents.find((e) => e.id === targetId);
                      setBulkMsg(
                        ev ? singleDeleteSuccessMessage(ev) : `Deleted transaction #${targetId}.`
                      );
                    }
                    setDeleteShortfall(null);
                    setConfirmDeleteEvId(null);
                  } catch (err) {
                    setMutErr(
                      err instanceof Error ? err.message : "Failed to delete event"
                    );
                  } finally {
                    setMutBusy(false);
                  }
                }}
                onCancel={() => setDeleteShortfall(null)}
              />
            )}

            <HoldingEventEditForm
              key={editingEvId}
              detail={detail}
              editingEvId={editingEvId}
              evDraft={evDraft}
              setEvDraft={setEvDraft}
              mutBusy={mutBusy}
              setMutBusy={setMutBusy}
              setMutErr={setMutErr}
              editShortfall={editShortfall}
              setEditShortfall={setEditShortfall}
              onEditEvent={onEditEvent}
              setEditingEvId={setEditingEvId}
            />


            <div className="border border-rule rounded-box overflow-auto max-h-[300px]" tabIndex={0}>
              <table className="cv-ledger-table cv-ledger-table-compact cv-transactions-table w-full text-xs sm:text-sm">
                <thead>
                  <tr>
                    {selecting && (
                      <th className="w-8">
                        <Checkbox
                          aria-label="Select all transactions"
                          checked={allSelected}
                          indeterminate={someSelected}
                          onCheckedChange={(checked) => {
                            setConfirmBulkDelete(false);
                            setSelectedIds(
                              checked ? new Set(detail.events.map((e) => e.id)) : new Set()
                            );
                          }}
                        />
                      </th>
                    )}
                    <th>Date</th>
                    <th>Type</th>
                    <th className="num">Qty</th>
                    <th className="num">Amount</th>
                    <th>Action</th>
                  </tr>
                </thead>
                <tbody>
                  {detail.events.map((ev) => (
                    <React.Fragment key={ev.id}>
                      <tr>
                        {selecting && (
                          <td>
                            <Checkbox
                              aria-label={`Select transaction ${ev.id}`}
                              checked={selectedIds.has(ev.id)}
                              onCheckedChange={(checked) => {
                                setConfirmBulkDelete(false);
                                setSelectedIds((prev) => {
                                  const next = new Set(prev);
                                  if (checked) next.add(ev.id);
                                  else next.delete(ev.id);
                                  return next;
                                });
                              }}
                            />
                          </td>
                        )}
                        <td className="font-mono-figure text-xs whitespace-nowrap sm:text-xs">
                          {ev.trade_date}
                        </td>
                        <td className="text-xs sm:text-xs">
                          <span className="break-words">
                            {isFdSnapshot(ev) ? "Bank balance" : eventTypeLabel(ev.event_type)}
                          </span>
                          {ev.linked_vest_key && (
                            <span className="ml-1 inline-block rounded px-1 py-0.5 text-2xs font-medium bg-surface-sunken text-ink-muted border border-rule">
                              Cover sale
                            </span>
                          )}
                          {ev.event_type === "RSU_VEST" &&
                            ev.withheld_shares &&
                            Number(ev.withheld_shares) > 0 && (
                              <span className="ml-1 text-2xs text-ink-muted">
                                ({ev.withheld_shares} withheld)
                              </span>
                            )}
                          <span className="block text-2xs text-ink-muted [overflow-wrap:anywhere]">
                            {accountNameWithOwner(ev.account_label, ev.owner_pan)}
                          </span>
                        </td>
                        <td className="num whitespace-nowrap">
                          <span className="inline-flex flex-col items-end">
                            <span>
                              {hidesEventUnitsAndPrice({
                                instrument_kind: detail.holding.kind,
                                event_type: ev.event_type,
                              })
                                ? "—"
                                : formatUnits(ev.quantity, 3)}
                            </span>
                            {ev.statement_note && (
                              <span className="text-2xs text-ink-muted text-right max-w-[180px] whitespace-normal leading-tight">
                                {ev.statement_note}
                              </span>
                            )}
                          </span>
                        </td>
                        <td className="num">
                          <span
                            className={`inline-flex flex-col items-end gap-0.5 ${
                              // Room for the badge's longest word beside the rate link.
                              ev.quality_reasons?.includes("fx_rate_missing") ? "min-w-20" : ""
                            }`}
                          >
                            {showsEventAmount(ev) ? (
                              <Money
                                value={ev.amount}
                                privacy={privacy}
                                decimals={2}
                                currency={ev.currency}
                              />
                            ) : (
                              <span className="text-ink-muted">—</span>
                            )}
                            {ev.tds && (
                              <span className="text-2xs text-ink-muted">
                                TDS: <Money value={ev.tds} privacy={privacy} decimals={2} />
                              </span>
                            )}
                            <QualityBadge
                              quality={ev.quality}
                              subject={`${eventTypeLabel(ev.event_type)} on ${ev.trade_date}`}
                              compact
                            />
                          </span>
                        </td>
                        <td>
                          <span className="inline-flex flex-wrap items-center gap-0.5 sm:gap-1.5">
                            {needsCostOrDate(ev) && !ev.nps_scheme_change && (
                              <Button
                                variant="link"
                                size="sm"
                                onClick={() => {
                                  setMutErr(null);
                                  setBulkMsg(null);
                                  setBulkUndoToken(null);
                                  setEditingEvId(null);
                                  setConfirmDeleteEvId(null);
                                  setCostEntryEvId(ev.id);
                                }}
                              >
                                Enter cost
                              </Button>
                            )}
                            {ev.quality_reasons?.includes("fx_rate_missing") && (
                              <EnterRateButton quality={ev.quality} />
                            )}
                            {ev.source_kind !== "manual" && <OriginalFileButton fileId={`event-${ev.id}`} compact />}
                            <IconButton
                              size="sm"
                              label={`Edit transaction ${ev.id}`}
                              title={eventEditDisabledReason(ev) ?? "Edit transaction"}
                              disabled={Boolean(eventEditDisabledReason(ev))}
                              onClick={() => {
                                if (eventEditDisabledReason(ev)) return;
                                setMutErr(null);
                                setBulkMsg(null);
                                setBulkUndoToken(null);
                                setEditShortfall(null);
                                setConfirmDeleteEvId(null);
                                setCostEntryEvId(null);
                                setEditingEvId(ev.id);
                                setEvDraft(eventFormValues(ev));
                              }}
                            >
                              <Pencil />
                            </IconButton>
                            <IconButton
                              size="sm"
                              label={`Duplicate transaction ${ev.id}`}
                              title={duplicateReason(ev) ?? "Duplicate transaction"}
                              disabled={Boolean(duplicateReason(ev))}
                              onClick={() => onDuplicateEvent(ev)}
                            >
                              <Copy />
                            </IconButton>
                            <IconButton
                              size="sm"
                              label={`Delete transaction ${ev.id}`}
                              title="Delete transaction"
                              onClick={() => {
                                setEditingEvId(null);
                                setBulkMsg(null);
                                setBulkUndoToken(null);
                                setConfirmDeleteEvId(ev.id);
                              }}
                              variant="ghost-danger"
                            >
                              <Trash2 />
                            </IconButton>
                          </span>
                        </td>
                      </tr>
                      {confirmDeleteEvId === ev.id && (
                        <tr>
                          <td colSpan={selecting ? 6 : 5} className="bg-surface-sunken">
                            <div className="flex flex-wrap items-center gap-2 py-1 text-xs">
                              <span className="font-semibold text-ink">
                                {singleDeleteConfirmPrompt(
                                  normalizedEvents.find((e) => e.id === ev.id) ?? ev,
                                  normalizedEvents
                                )}
                              </span>
                              <Button
                                variant="danger"
                                size="sm"
                                disabled={mutBusy}
                                onClick={async () => {
                                  setMutBusy(true);
                                  setMutErr(null);
                                  setDeleteShortfall(null);
                                  setBulkUndoToken(null);
                                  try {
                                    await onDeleteEvent(ev.id);
                                    setConfirmDeleteEvId(null);
                                    setSelectedIds((prev) => {
                                      const next = new Set(prev);
                                      next.delete(ev.id);
                                      return next;
                                    });
                                    setBulkMsg(singleDeleteSuccessMessage(ev));
                                  } catch (err) {
                                    if (
                                      err instanceof ApiError &&
                                      err.status === 409 &&
                                      err.shortfalls.length > 0
                                    ) {
                                      setConfirmDeleteEvId(null);
                                      setDeleteShortfall({
                                        shortfalls: err.shortfalls,
                                        message: err.message,
                                        eventIds: [ev.id],
                                      });
                                    } else {
                                      setMutErr(
                                        err instanceof Error ? err.message : "Failed to delete event"
                                      );
                                    }
                                  } finally {
                                    setMutBusy(false);
                                  }
                                }}
                              >
                                Delete
                              </Button>
                              <Button size="sm" onClick={() => setConfirmDeleteEvId(null)}>
                                Cancel
                              </Button>
                            </div>
                          </td>
                        </tr>
                      )}
                    </React.Fragment>
                  ))}
                </tbody>
              </table>
            </div>
            <BulkEditDialog
              open={bulkEditOpen}
              onOpenChange={setBulkEditOpen}
              selectedEvents={selectedEvents}
              allEvents={normalizedEvents}
              privacy={privacy}
              onApplied={async ({ message, undoToken }) => {
                setMutErr(null);
                setBulkMsg(message);
                setBulkUndoToken(undoToken);
                exitSelection();
                await onEventsChanged();
              }}
            />
          </div>
  );
};
