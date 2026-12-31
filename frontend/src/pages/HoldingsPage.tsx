import React, { useEffect, useMemo, useRef, useState } from "react";
import { Download, Plus, Upload } from "../components/ui/icons";
import type { components } from "../api/schema";
import { ApiError, apiJson } from "../lib/api";
import {
  bulkDeleteSuccessMessage,
  selectionDeleteExpansion,
  singleDeleteSuccessMessage,
} from "../lib/eventSelection";
import { HoldingsEventsTab } from "../components/holdings/HoldingsEventsTab";
import { HoldingsLotsTab } from "../components/holdings/HoldingsLotsTab";
import { HoldingsPositionsTab, type PosFilter } from "../components/holdings/HoldingsPositionsTab";
import { useAllEvents } from "../hooks/useAllEvents";
import { useHoldingsEvents } from "../hooks/useHoldingsEvents";
import { ShortfallNotice } from "../components/common/ShortfallNotice";
import type { EventEditPayload } from "../lib/eventEdit";
import NpsPanel from "../components/nps/NpsPanel";
import { Button, Callout, Tabs, buttonClass } from "../components/ui";

type RecentEventDto = components["schemas"]["RecentEventDto"];
type LotDto = components["schemas"]["LotDto"];
type HoldingDto = components["schemas"]["HoldingDto"];
type UnmatchedSaleDto = components["schemas"]["UnmatchedSaleDto"];
type HoldingsSummaryResponse = components["schemas"]["HoldingsSummaryResponse"];
type AccountDto = components["schemas"]["AccountDto"];

export interface HoldingsPageProps {
  holdings: HoldingDto[];
  lots: LotDto[];
  events: RecentEventDto[];
  unmatchedSales: UnmatchedSaleDto[];
  selectedPan?: string;
  selectedInstrumentId?: number | null;
  bucket?: string;
  privacy: boolean;
  sampleMode?: boolean;
  onSelectInstrument: (id: number | null) => void;
  onOpenManualPanel: () => void;
  onOpenInbox: () => void;
  onEditEvent: (eventId: number, payload: EventEditPayload) => Promise<void>;
  onDeleteEvent: (eventId: number, confirmShortfall?: boolean) => Promise<void>;
  onBulkDeleteEvents: (eventIds: number[], confirmShortfall?: boolean) => Promise<void>;
  summary?: HoldingsSummaryResponse | null;
  accounts?: AccountDto[];
  onDataChanged?: () => Promise<void>;
  notice?: string | null;
}

export const HoldingsPage: React.FC<HoldingsPageProps> = ({
  holdings,
  lots,
  events: newestEvents,
  unmatchedSales,
  selectedPan,
  selectedInstrumentId = null,
  bucket = "all",
  privacy,
  sampleMode = false,
  onSelectInstrument,
  onOpenManualPanel,
  onOpenInbox,
  onEditEvent,
  onDeleteEvent,
  onBulkDeleteEvents,
  summary = null,
  accounts = [],
  onDataChanged,
  notice = null,
}) => {
  const ownerByAccount = useMemo(
    () => new Map(accounts.map((a) => [a.id, a.owner_pan])),
    [accounts]
  );
  const [subTab, setSubTab] = useState<"positions" | "lots" | "events">("positions");
  // Kept here so the chosen filter is still set after a visit to another tab.
  const [posFilter, setPosFilter] = useState<PosFilter>("all");
  const eventTotal = Math.max(summary?.ledger_event_count ?? 0, newestEvents.length);
  const {
    events,
    error: eventsError,
    retry: retryEvents,
  } = useAllEvents({
    events: newestEvents,
    total: eventTotal,
    wanted: subTab === "events",
    panId: selectedPan ?? "",
    bucket,
  });
  const ev = useHoldingsEvents({
    events,
    subTab,
    privacy,
    scopeKey: `${selectedPan ?? ""}|${bucket}`,
    onDeleteEvent,
  });
  const {
    actionMsg,
    actionErr,
    deleteShortfall,
    setDeleteShortfall,
    actionBusy,
    setActionBusy,
    setActionErr,
    setActionMsg,
    setSelectedEventIds,
    setConfirmBulkDelete,
    bulkUndo,
    setBulkUndo,
  } = ev;

  // The notice sits above the table, so a refused delete further down would seem to do nothing.
  const shortfallRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!deleteShortfall) return;
    shortfallRef.current?.scrollIntoView?.({ block: "center" });
    shortfallRef.current?.focus({ preventScroll: true });
  }, [deleteShortfall]);

  // Most people have no NPS, so the block comes first only for those who do. It keeps its place
  // while they add their first contribution in it.
  const npsScope = `${selectedPan ?? ""}|${bucket}`;
  const hasNps = bucket === "nps" || holdings.some((h) => h.kind === "nps");
  const [npsPlace, setNpsPlace] = useState({ scope: npsScope, first: hasNps });
  if (npsPlace.scope !== npsScope) setNpsPlace({ scope: npsScope, first: hasNps });
  const npsFirst = npsPlace.first;
  const npsPanel = (bucket === "all" || bucket === "nps") && (
    <NpsPanel privacy={privacy} selectedPan={selectedPan} onChanged={onDataChanged} />
  );

  return (
    <div className="space-y-4">
      <h1 className="sr-only">Holdings</h1>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Tabs
          label="Holdings views"
          value={subTab}
          onValueChange={setSubTab}
          items={[
            { value: "positions", label: `Positions (${holdings.length})` },
            { value: "lots", label: `Open lots (${lots.length})` },
            { value: "events", label: `Ledger events (${eventTotal})` },
          ]}
        />

        <div className="flex flex-wrap items-center gap-2">
          <Button variant="primary" icon={<Plus />} onClick={onOpenManualPanel}>
            Add transaction / asset
          </Button>
          <Button icon={<Upload />} onClick={onOpenInbox}>
            Import CAS / Excel
          </Button>
          <a
            href="/api/export/ledger.zip"
            download={sampleMode ? "chavanni_sample_ledger.zip" : "chavanni_ledger.zip"}
            title="Complete importable ledger archive: portfolio, history, corporate actions, tax-class choices and settings"
            className={buttonClass("secondary", "md")}
          >
            <Download />
            <span>Full ledger archive</span>
          </a>
          <a
            href={
              selectedPan
                ? `/api/export/ledger.csv?pan_id=${encodeURIComponent(selectedPan)}`
                : "/api/export/ledger.csv"
            }
            download={sampleMode ? "chavanni_sample_ledger.csv" : "chavanni_ledger.csv"}
            title="Current ledger events as CSV"
            className={buttonClass("secondary", "md")}
          >
            <Download />
            <span>Export CSV</span>
          </a>
        </div>
      </div>

      {notice && (
        <div role="status">
          <Callout tone="success">{notice}</Callout>
        </div>
      )}
      {npsFirst && subTab === "positions" && npsPanel}

      {actionMsg && (
        <div role="status">
          <Callout
            tone="success"
            action={
              bulkUndo && (
                <Button
                  size="sm"
                  disabled={actionBusy}
                  onClick={async () => {
                    setActionBusy(true);
                    setActionErr(null);
                    try {
                      const res = await apiJson<components["schemas"]["BulkEditUndoResponse"]>(
                        "/api/events/bulk-edit/undo",
                        {
                          method: "POST",
                          headers: { "Content-Type": "application/json" },
                          body: JSON.stringify({ undo_token: bulkUndo.token }),
                        }
                      );
                      setBulkUndo(null);
                      setActionMsg(res.message);
                      await onDataChanged?.();
                    } catch (err) {
                      if (err instanceof ApiError && err.status === 404) {
                        setBulkUndo(null);
                      }
                      setActionErr(
                        err instanceof Error ? err.message : "Could not undo bulk edit"
                      );
                    } finally {
                      setActionBusy(false);
                    }
                  }}
                >
                  Undo
                </Button>
              )
            }
          >
            {actionMsg}
          </Callout>
        </div>
      )}
      {actionErr && (
        <Callout tone="error">{actionErr}</Callout>
      )}
      {deleteShortfall && (
        <ShortfallNotice
          ref={shortfallRef}
          shortfalls={deleteShortfall.shortfalls}
          message={deleteShortfall.message}
          busy={actionBusy}
          confirmLabel="Delete anyway"
          onConfirm={async () => {
            setActionBusy(true);
            setActionErr(null);
            setBulkUndo(null);
            try {
              if (deleteShortfall.eventId !== undefined) {
                const targetId = deleteShortfall.eventId;
                const targetEv = events.find((e) => e.id === targetId);
                await onDeleteEvent(targetId, true);
                setSelectedEventIds((prev) => {
                  const next = new Set(prev);
                  next.delete(targetId);
                  return next;
                });
                setActionMsg(
                  targetEv
                    ? singleDeleteSuccessMessage(targetEv)
                    : `Deleted transaction #${targetId}.`
                );
              } else {
                const ids = deleteShortfall.eventIds ?? [];
                const expansion = selectionDeleteExpansion(events, new Set(ids));
                await onBulkDeleteEvents(ids, true);
                setSelectedEventIds(new Set());
                setConfirmBulkDelete(false);
                setActionMsg(bulkDeleteSuccessMessage(ids.length, expansion));
              }
              setDeleteShortfall(null);
            } catch (err) {
              setActionErr(
                err instanceof Error ? err.message : "Failed to delete transaction"
              );
            } finally {
              setActionBusy(false);
            }
          }}
          onCancel={() => setDeleteShortfall(null)}
        />
      )}

      {subTab === "positions" && (
        <HoldingsPositionsTab
          holdings={holdings}
          unmatchedSales={unmatchedSales}
          selectedInstrumentId={selectedInstrumentId}
          privacy={privacy}
          onSelectInstrument={onSelectInstrument}
          posFilter={posFilter}
          onPosFilter={setPosFilter}
          summary={summary}
          ownerByAccount={ownerByAccount}
        />
      )}
      {!npsFirst && subTab === "positions" && npsPanel}

      {subTab === "lots" && (
        <HoldingsLotsTab lots={lots} privacy={privacy} onSelectInstrument={onSelectInstrument} />
      )}

      {subTab === "events" && (
        <HoldingsEventsTab
          ev={ev}
          loaded={events.length}
          total={eventTotal}
          loadError={eventsError}
          privacy={privacy}
          onRetryLoad={retryEvents}
          onEditEvent={onEditEvent}
          onSelectInstrument={onSelectInstrument}
          onBulkDeleteEvents={onBulkDeleteEvents}
          onDataChanged={onDataChanged}
        />
      )}
    </div>
  );
};
