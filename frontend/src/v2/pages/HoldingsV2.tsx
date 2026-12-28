import React, { Suspense, useMemo, useState } from "react";
import { HoldingsEventsTab } from "../../components/holdings/HoldingsEventsTab";
import { HoldingsLotsTab } from "../../components/holdings/HoldingsLotsTab";
import type { PosFilter } from "../../components/holdings/HoldingsPositionsTab";
import { useAllEvents } from "../../hooks/useAllEvents";
import { useHoldingsEvents } from "../../hooks/useHoldingsEvents";
import { ShortfallNotice } from "../../components/common/ShortfallNotice";
import NpsPanel from "../adapted/components/nps/NpsPanel";
import { Callout, Tabs } from "../../components/ui";
import type { HoldingsPageProps } from "../../pages/HoldingsPage";
import { Positions } from "../components/Positions";
import { ALL_FUNDS } from "../components/holdingFigures";
import { DataAgeProvider } from "../components/UpdatedOn";
import type { OverviewNavigate } from "../lib/navigate";

const CashView = React.lazy(() => import("../components/CashView"));

type Props = Omit<HoldingsPageProps, "sampleMode" | "onOpenManualPanel" | "onOpenInbox" | "onDataChanged"> & {
  onDataChanged: () => Promise<void>;
  onNavigate: OverviewNavigate;
};

/** Our Holdings: the same tabs and actions as the original, with our own Positions. */
export const HoldingsV2: React.FC<Props> = ({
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
  onDataChanged,
  onNavigate,
}) => {
  const ownerByAccount = useMemo(
    () => new Map(accounts.map((a) => [a.id, a.owner_pan])),
    [accounts]
  );
  const [subTab, setSubTab] = useState<"positions" | "lots" | "events">("positions");
  // Kept here so the chosen filter is still set after a visit to another tab.
  const [posFilter, setPosFilter] = useState<PosFilter>("all");
  const [fundType, setFundType] = useState(ALL_FUNDS);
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

      {subTab === "positions" && bucket === "cash" && (
        <Suspense fallback={<div className="h-64" />}>
          <CashView
            panId={selectedPan ?? ""}
            token={holdings}
            privacy={privacy}
            onNavigate={(tab, options) =>
              tab === "holdings" && options?.instrumentId
                ? onSelectInstrument(options.instrumentId)
                : onNavigate(tab, options)
            }
            onChanged={onDataChanged}
          />
        </Suspense>
      )}
      {subTab === "positions" && bucket !== "cash" && (
        <DataAgeProvider panId={selectedPan ?? ""} bucket={bucket} token={holdings} privacy={privacy}>
          <Positions
            holdings={holdings}
            unmatchedSales={unmatchedSales}
            panId={selectedPan ?? ""}
            bucket={bucket}
            selectedInstrumentId={selectedInstrumentId}
            privacy={privacy}
            onSelectInstrument={onSelectInstrument}
            filter={posFilter}
            onFilter={setPosFilter}
            fundType={fundType}
            onFundType={setFundType}
            summary={summary}
            ownerByAccount={ownerByAccount}
          />
        </DataAgeProvider>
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
