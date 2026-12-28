import React, { useMemo, useState } from "react";
import type { components } from "../api/schema";
import { HoldingsEventsTab } from "../components/holdings/HoldingsEventsTab";
import { HoldingsLotsTab } from "../components/holdings/HoldingsLotsTab";
import { HoldingsPositionsTab, type PosFilter } from "../components/holdings/HoldingsPositionsTab";
import { useAllEvents } from "../hooks/useAllEvents";
import { useHoldingsEvents } from "../hooks/useHoldingsEvents";
import { ShortfallNotice } from "../components/common/ShortfallNotice";
import type { EventEditPayload } from "../lib/eventEdit";
import NpsPanel from "../components/nps/NpsPanel";
import { Callout, Tabs } from "../components/ui";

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
  onSelectInstrument: (id: number | null) => void;
  onEditEvent: (eventId: number, payload: EventEditPayload) => Promise<void>;
  onDeleteEvent: (eventId: number, confirmShortfall?: boolean) => Promise<void>;
  onBulkDeleteEvents: (eventIds: number[], confirmShortfall?: boolean) => Promise<void>;
  summary?: HoldingsSummaryResponse | null;
  accounts?: AccountDto[];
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
  onSelectInstrument,
  onEditEvent,
  onDeleteEvent,
  onBulkDeleteEvents,
  summary = null,
  accounts = [],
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
  } = ev;

  // Most people have no NPS, so the block comes first only for those who do.
  const npsFirst = bucket === "nps" || holdings.some((h) => h.kind === "nps");
  const npsPanel = (bucket === "all" || bucket === "nps") && (
    <NpsPanel part="figures" privacy={privacy} selectedPan={selectedPan} />
  );

  return (
    <div className="space-y-4">
      <h1 className="sr-only">Holdings</h1>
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

      {notice && (
        <div role="status">
          <Callout tone="success">{notice}</Callout>
        </div>
      )}
      {npsFirst && npsPanel}

      {actionMsg && (
        <div role="status">
          <Callout tone="success">{actionMsg}</Callout>
        </div>
      )}
      {actionErr && (
        <Callout tone="error">{actionErr}</Callout>
      )}
      {deleteShortfall && (
        <ShortfallNotice
          shortfalls={deleteShortfall.shortfalls}
          message={deleteShortfall.message}
          busy={actionBusy}
          confirmLabel="Delete anyway"
          onConfirm={async () => {
            setActionBusy(true);
            setActionErr(null);
            try {
              if (deleteShortfall.eventId !== undefined) {
                await onDeleteEvent(deleteShortfall.eventId, true);
                setSelectedEventIds((prev) => {
                  const next = new Set(prev);
                  next.delete(deleteShortfall.eventId as number);
                  return next;
                });
                setActionMsg(`Deleted transaction #${deleteShortfall.eventId}.`);
              } else {
                const ids = deleteShortfall.eventIds ?? [];
                await onBulkDeleteEvents(ids, true);
                setSelectedEventIds(new Set());
                setConfirmBulkDelete(false);
                setActionMsg(`Deleted ${ids.length} selected transaction(s).`);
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
          onRetryLoad={retryEvents}
          onEditEvent={onEditEvent}
          onSelectInstrument={onSelectInstrument}
          onBulkDeleteEvents={onBulkDeleteEvents}
        />
      )}
    </div>
  );
};
