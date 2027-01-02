import React, { Suspense, useEffect, useMemo, useRef, useState } from "react";
import { HoldingsEventsTab } from "../../components/holdings/HoldingsEventsTab";
import { HoldingsLotsTab } from "../adapted/components/holdings/HoldingsLotsTab";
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
import { TypeHeader } from "../components/TypeHeader";
import { DataAgeProvider } from "../components/UpdatedOn";
import type { PluginsRefresh } from "../../components/overview/OverviewPluginCards";
import { useLoaded } from "../hooks/useLoaded";
import { useRangedReport } from "../hooks/useRangedReport";
import { isStockBucket, viewFor, type HoldingsView } from "../lib/holdingsView";
import type { OverviewNavigate } from "../lib/navigate";
import type { components } from "../../api/schema";
import { PlanBlock } from "../components/planning/PlanBlock";
import { usePlan } from "../hooks/usePlan";
import { partFor } from "../lib/planning";
import { FUNDS_BUCKET, topBucket } from "../lib/buckets";
import { STAYS_IN_REACH, usePartStart } from "../lib/partStart";

/** More holdings than this, of every type together, and the list is a view of its own. */
const LONG_LIST = 15;

type StockViews = components["schemas"]["StockViewsResponse"];
type Overview = components["schemas"]["OverviewResponse"];
type Split = components["schemas"]["HoldingsV2Response"];

const MoneySent = React.lazy(() => import("../components/stockMoney/MoneySent").then((m) => ({ default: m.MoneySent })));
const Dividends = React.lazy(() => import("../components/stockMoney/Dividends").then((m) => ({ default: m.Dividends })));
const Fees = React.lazy(() => import("../components/stockMoney/Fees").then((m) => ({ default: m.Fees })));
const CashView = React.lazy(() => import("../components/CashView"));
const CashJar = React.lazy(() => import("../components/cashJar/CashJar"));
const ClosedInvestments = React.lazy(() => import("../components/ClosedInvestments").then((m) => ({ default: m.ClosedInvestments })));
const Jewellery = React.lazy(() => import("../components/Jewellery").then((m) => ({ default: m.Jewellery })));
const PlanReview = React.lazy(() => import("../components/planning/PlanReview").then((m) => ({ default: m.PlanReview })));
const Rebalance = React.lazy(() => import("../components/rebalance/Rebalance"));
const TypePerformance = React.lazy(() => import("../components/TypePerformance"));
const OverviewSectionEmpty = React.lazy(() =>
  import("../adapted/components/overview/OverviewSectionEmpty").then((m) => ({ default: m.OverviewSectionEmpty }))
);

/** As tall as the window, so a page that is scrolled down stays there while a tab loads. */
const Placeholder: React.FC = () => <div className="min-h-dvh" />;

type Props = Omit<HoldingsPageProps, "sampleMode" | "onOpenManualPanel" | "onOpenInbox" | "onDataChanged"> & {
  onDataChanged: () => Promise<void>;
  onNavigate: OverviewNavigate;
  /** What is shown, kept in the address. */
  view: HoldingsView;
  onView: (view: HoldingsView) => void;
  onSelectBucket: (bucket: string) => void;
  pluginsRefresh?: PluginsRefresh;
  themeKey: string;
};

/**
 * Our Holdings: the same tabs and actions as the original, with our own Positions. With an asset
 * type chosen, it is the one page of that type, under figures that stay the same on every tab.
 */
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
  view: chosenView,
  onView,
  onSelectBucket,
  pluginsRefresh,
  themeKey,
}) => {
  const view = viewFor(bucket, chosenView);
  const isCash = bucket === "cash";
  const isType = bucket !== "all" && !isCash;
  const ownerByAccount = useMemo(
    () => new Map(accounts.map((a) => [a.id, a.owner_pan])),
    [accounts]
  );
  const stocks = isStockBucket(bucket) ? bucket : null;
  const scope = new URLSearchParams({ bucket });
  if (selectedPan) scope.set("pan_id", selectedPan);
  const { data: has, failed: hasFailed } = useLoaded<StockViews>(stocks && `/api/stock-views?${scope}`, holdings);
  const overview = useRangedReport<Overview>("type_value", isType ? `/api/overview?${scope}` : null, holdings);
  const money = ([["sent", "Money sent"], ["dividends", "Dividends"], ["fees", "Fees"]] as const).filter(
    // The one in view stays until the answer is there, so a reload doesn't jump.
    ([id]) => stocks && (has ? has[id] : !hasFailed && view === id)
  );
  const eventTotal = Math.max(summary?.ledger_event_count ?? 0, newestEvents.length);
  // A type nothing was ever added to has nothing for a tab to show.
  const nothing = isType && holdings.length === 0 && lots.length === 0 && eventTotal === 0 && unmatchedSales.length === 0;
  // Every type together is a long page: each type's figures first, and the holdings as a list of their own.
  const split = bucket === "all" && holdings.length > LONG_LIST;
  const place = topBucket(bucket);
  const { plan, loaded: planLoaded } = usePlan(privacy);
  // The tab in view stays until the plan is there, so a reload doesn't jump.
  const reviewed = bucket !== "all" && (planLoaded ? plan !== null && partFor(plan, place).questions.length > 0 : view === "review");
  // The same answer Positions reads, for how many funds of Indian shares there are.
  const funds = useLoaded<Split>(bucket === FUNDS_BUCKET ? `/api/holdings-v2?${scope}` : null, holdings);
  // The tab in view stays until the answer is there, so a reload doesn't jump.
  const rebalanced = bucket === FUNDS_BUCKET && (funds.data ? funds.data.equity_fund_count >= 2 : !funds.failed && view === "rebalance");
  const items: Array<{ value: HoldingsView; label: string }> = [
    // Bank accounts are in the cash too, but not in this count.
    ...(split
      ? [{ value: "positions" as const, label: "By type" }, { value: "list" as const, label: `All holdings (${holdings.length})` }]
      : [{ value: "positions" as const, label: isCash ? "Accounts" : `${bucket === "all" ? "Positions" : "Holdings"} (${holdings.length})` }]),
    ...(isCash ? [{ value: "jar" as const, label: "Cash in and out" }] : [{ value: "closed" as const, label: "Closed" }]),
    ...(isType ? [{ value: "performance" as const, label: "Performance" }] : []),
    ...(reviewed ? [{ value: "review" as const, label: "Review" }] : []),
    ...(rebalanced ? [{ value: "rebalance" as const, label: "Rebalance" }] : []),
    ...money.map(([value, label]) => ({ value, label })),
    ...((isType || isCash) && lots.length === 0 ? [] : [{ value: "lots" as const, label: `Open lots (${lots.length})` }]),
    ...((isType || isCash) && eventTotal === 0 ? [] : [{ value: "events" as const, label: `Ledger events (${eventTotal})` }]),
  ];
  const subTab = !nothing && items.some((item) => item.value === view) ? view : "positions";
  // Kept here so the chosen filter is still set after a visit to another tab.
  const [posFilter, setPosFilter] = useState<PosFilter>("all");
  const [fundType, setFundType] = useState(ALL_FUNDS);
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

  const { bar, chosen } = usePartStart<HTMLDivElement>(subTab);
  // A type without tabs keeps its answers in the plan's own row.
  const onReview = !nothing && reviewed ? () => onView("review") : undefined;
  // Every type together: the totals come first and stay, and the views go under them.
  const totalsFirst = bucket === "all" && !nothing && holdings.length > 0;
  const inPositions = subTab === "positions" || subTab === "list";
  const tabs = !nothing && items.length > 1 && (
    <div ref={bar} data-testid="section-strip" className={`${STAYS_IN_REACH} -mx-1 px-1 pt-1 ${totalsFirst && !inPositions ? "mb-4" : ""}`}>
      <Tabs
        label="Holdings views"
        value={subTab}
        onValueChange={(next) => {
          chosen();
          onView(next);
        }}
        items={items}
      />
    </div>
  );
  const notices = (
    <>
      {notice && (
        <div role="status">
          <Callout tone="success">{notice}</Callout>
        </div>
      )}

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
    </>
  );
  const positions = (
    <>
      {nothing && (
        <Suspense fallback={<Placeholder />}>
          {overview.data && <OverviewSectionEmpty data={overview.data} bucket={bucket} heading="h2" />}
        </Suspense>
      )}
      {(inPositions || totalsFirst) && !isCash && !nothing && (
          <Positions
            part={!inPositions ? "head" : split ? (subTab === "list" ? "list" : "types") : undefined}
            strip={totalsFirst ? tabs : undefined}
            onList={() => onView("list")}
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
      )}
    </>
  );
  const content = (
    <>
      {npsFirst && subTab === "positions" && npsPanel}
      {subTab === "positions" && (bucket === "metals" || bucket === "gold") ? (
        <Suspense fallback={<Placeholder />}>
          <Jewellery panId={selectedPan ?? ""} refreshToken={holdings} privacy={privacy}>{positions}</Jewellery>
        </Suspense>
      ) : (
        positions
      )}
      {!npsFirst && subTab === "positions" && npsPanel}

      {subTab === "closed" && (
        <Suspense fallback={<Placeholder />}>
          <ClosedInvestments key={bucket} bucket={bucket} panId={selectedPan ?? ""} refreshToken={holdings} privacy={privacy} />
        </Suspense>
      )}
      {subTab === "performance" && (
        <Suspense fallback={<Placeholder />}>
          <TypePerformance
            bucket={bucket}
            panId={selectedPan ?? ""}
            overview={overview}
            themeKey={themeKey}
            privacy={privacy}
            pluginsRefresh={pluginsRefresh}
            onNavigate={onNavigate}
            onSelectBucket={onSelectBucket}
          />
        </Suspense>
      )}
      {subTab === "review" && (
        <Suspense fallback={<Placeholder />}>
          <PlanReview place={place} privacy={privacy} />
        </Suspense>
      )}
      {subTab === "rebalance" && (
        <Suspense fallback={<Placeholder />}>
          <Rebalance panId={selectedPan ?? ""} token={holdings} privacy={privacy} />
        </Suspense>
      )}
      {stocks && (
        <Suspense fallback={<Placeholder />}>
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
    </>
  );
  if (isCash) {
    const open: OverviewNavigate = (tab, options) =>
      tab === "holdings" && options?.instrumentId ? onSelectInstrument(options.instrumentId) : onNavigate(tab, options);
    return (
      <Suspense fallback={<Placeholder />}>
        <CashView
          panId={selectedPan ?? ""}
          token={holdings}
          privacy={privacy}
          onNavigate={open}
          onChanged={onDataChanged}
          tabs={<>{tabs}{subTab === "positions" && <PlanBlock place={place} privacy={privacy} onReview={onReview} />}{notices}</>}
        >
          {subTab === "jar" ? (
            <CashJar panId={selectedPan ?? ""} token={holdings} privacy={privacy} onNavigate={open} />
          ) : (
            subTab !== "positions" && content
          )}
        </CashView>
      </Suspense>
    );
  }
  return (
    <DataAgeProvider panId={selectedPan ?? ""} bucket={bucket} token={holdings} privacy={privacy}>
      <div className="space-y-4">
        {isType ? (
          <TypeHeader bucket={bucket} holdings={holdings} summary={summary} overview={overview} privacy={privacy} onSelectBucket={onSelectBucket} />
        ) : (
          <h1 className="sr-only">Holdings</h1>
        )}
        {!totalsFirst && tabs}
        {isType && subTab === "positions" && <PlanBlock place={place} privacy={privacy} onReview={onReview} />}
        {notices}
        {content}
      </div>
    </DataAgeProvider>
  );
};
