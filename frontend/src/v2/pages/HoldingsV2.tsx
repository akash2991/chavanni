import React, { Suspense, useEffect, useMemo, useRef, useState } from "react";
import { HoldingsEventsTab } from "../../components/holdings/HoldingsEventsTab";
import { HoldingsLotsTab } from "../../components/holdings/HoldingsLotsTab";
import type { PosFilter } from "../../components/holdings/HoldingsPositionsTab";
import { useAllEvents } from "../../hooks/useAllEvents";
import { useHoldingsEvents } from "../../hooks/useHoldingsEvents";
import { ShortfallNotice } from "../../components/common/ShortfallNotice";
import NpsPanel from "../adapted/components/nps/NpsPanel";
import { Button, Callout, Tabs } from "../../components/ui";
import { ApiError, apiJson } from "../../lib/api";
import {
  bulkDeleteSuccessMessage,
  selectionDeleteExpansion,
  singleDeleteSuccessMessage,
} from "../../lib/eventSelection";
import type { HoldingsPageProps } from "../../pages/HoldingsPage";
import { Positions } from "../components/Positions";
import { ALL_FUNDS } from "../components/holdingFigures";
import { DataAgeProvider } from "../components/UpdatedOn";
import { useLoaded } from "../hooks/useLoaded";
import { isStockBucket, type HoldingsView } from "../lib/holdingsView";
import type { OverviewNavigate } from "../lib/navigate";
import type { components } from "../../api/schema";

type StockViews = components["schemas"]["StockViewsResponse"];

const MoneySent = React.lazy(() => import("../components/stockMoney/MoneySent").then((m) => ({ default: m.MoneySent })));
const Dividends = React.lazy(() => import("../components/stockMoney/Dividends").then((m) => ({ default: m.Dividends })));
const Fees = React.lazy(() => import("../components/stockMoney/Fees").then((m) => ({ default: m.Fees })));
const CashView = React.lazy(() => import("../components/CashView"));

type Props = Omit<HoldingsPageProps, "sampleMode" | "onOpenManualPanel" | "onOpenInbox" | "onDataChanged"> & {
  onDataChanged: () => Promise<void>;
  onNavigate: OverviewNavigate;
  /** What is shown, kept in the address. */
  view: HoldingsView;
  onView: (view: HoldingsView) => void;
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
  view,
  onView,
}) => {
  const ownerByAccount = useMemo(
    () => new Map(accounts.map((a) => [a.id, a.owner_pan])),
    [accounts]
  );
  const stocks = isStockBucket(bucket) ? bucket : null;
  const scope = new URLSearchParams({ bucket });
  if (selectedPan) scope.set("pan_id", selectedPan);
  const { data: has, failed: hasFailed } = useLoaded<StockViews>(stocks && `/api/stock-views?${scope}`, holdings);
  const money = ([["sent", "Money sent"], ["dividends", "Dividends"], ["fees", "Fees"]] as const).filter(
    // The one in view stays until the answer is there, so a reload doesn't jump.
    ([id]) => stocks && (has ? has[id] : !hasFailed && view === id)
  );
  const isMoney = view === "sent" || view === "dividends" || view === "fees";
  const subTab = isMoney && !money.some(([id]) => id === view) ? "positions" : view;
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
    subTab: subTab === "lots" || subTab === "events" ? subTab : "positions",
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

  const undoBulkEdit = async () => {
    if (!bulkUndo) return;
    setActionBusy(true);
    setActionErr(null);
    try {
      const res = await apiJson<components["schemas"]["BulkEditUndoResponse"]>("/api/events/bulk-edit/undo", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ undo_token: bulkUndo.token }),
      });
      setBulkUndo(null);
      setActionMsg(res.message);
      await onDataChanged();
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) setBulkUndo(null);
      setActionErr(err instanceof Error ? err.message : "Could not undo bulk edit");
    } finally {
      setActionBusy(false);
    }
  };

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
        onValueChange={onView}
        items={[
          { value: "positions", label: `${stocks ? "Holdings" : "Positions"} (${holdings.length})` },
          ...money.map(([value, label]) => ({ value, label })),
          { value: "lots", label: `Open lots (${lots.length})` },
          { value: "events", label: `Ledger events (${eventTotal})` },
        ]}
      />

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
                <Button size="sm" disabled={actionBusy} onClick={undoBulkEdit}>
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
                  targetEv ? singleDeleteSuccessMessage(targetEv) : `Deleted transaction #${targetId}.`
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

      {stocks && isMoney && subTab !== "positions" && (
        <Suspense fallback={<div className="h-96" />}>
          {subTab === "sent" && <MoneySent panId={selectedPan ?? ""} refreshToken={holdings} privacy={privacy} />}
          {subTab === "dividends" && <Dividends key={stocks} bucket={stocks} panId={selectedPan ?? ""} refreshToken={holdings} privacy={privacy} />}
          {subTab === "fees" && <Fees key={stocks} bucket={stocks} panId={selectedPan ?? ""} refreshToken={holdings} privacy={privacy} />}
        </Suspense>
      )}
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
