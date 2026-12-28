import React, { Suspense, useState } from "react";
import type { components } from "../../api/schema";
import { LoadError } from "../../components/common/LoadError";
import { OverviewOnboarding } from "../../components/overview/OverviewOnboarding";
import { OverviewSectionEmpty } from "../../components/overview/OverviewSectionEmpty";
import { OverviewPluginCards } from "../../components/overview/OverviewPluginCards";
import { UpdateNotice } from "../../components/overview/UpdateNotice";
import { Button } from "../../components/ui";
import { ChevronDown, ChevronRight } from "../../components/ui/icons";
import { useLoaded } from "../../hooks/useLoaded";
import { useScopedReport } from "../../hooks/useScopedReport";
import { ASSET_BUCKETS, METAL_BUCKETS } from "../../lib/buckets";
import type { OverviewPageProps } from "../../pages/OverviewPage";
import { AssetTypes } from "../components/AssetTypes";
import { Attention } from "../components/Attention";
import { CashflowChart, NetWorthChart, RealizedChart } from "../components/Charts";
import { NetWorthCard, Returns } from "../components/Headline";
import { HoldingList } from "../components/HoldingList";
import { People } from "../components/People";
import { DataAgeProvider } from "../components/UpdatedOn";

const MoreCards = React.lazy(() => import("../components/MoreCards"));

type ContributionsResponse = components["schemas"]["ContributionsResponse"];
type RealizedProfitResponse = components["schemas"]["RealizedProfitResponse"];
type SummaryV2Response = components["schemas"]["SummaryV2Response"];

export interface SummaryV2Props extends OverviewPageProps {
  panId: string;
  bucket: string;
  onSelectBucket: (bucket: string) => void;
}

const FILTERS = [...new Set([...ASSET_BUCKETS, ...METAL_BUCKETS].map((b) => b.id))].join(",");
const MORE_KEY = "chavanni_summary_more";

function savedMore(): boolean {
  try {
    return localStorage.getItem(MORE_KEY) === "open";
  } catch {
    return false;
  }
}

/** Our Summary: net worth, returns, people and asset types as cards and charts; the rest under More. */
export const SummaryV2: React.FC<SummaryV2Props> = (props) => {
  const { data, privacy, onNavigate, pluginsRefresh = null } = props;
  const empty = data.holdings_count === 0 && data.recent_events.length === 0;
  if (empty) {
    const onlyThisView =
      props.bucket !== "all" || props.sampleMode || (Boolean(props.panId) && props.hasAccounts);
    return (
      <div className="space-y-5">
        {onlyThisView ? (
          <>
            <UpdateNotice />
            <OverviewSectionEmpty
              data={data}
              bucket={props.bucket}
              onNavigate={onNavigate}
              onOpenManual={props.onOpenManual}
            />
          </>
        ) : (
          <OverviewOnboarding
            data={data}
            launchMode={props.launchMode ?? "web"}
            onOpenBackups={props.onOpenBackups}
            onNavigate={onNavigate}
            onOpenManual={props.onOpenManual}
            onEnterSample={props.onEnterSample}
          />
        )}
        <OverviewPluginCards
          cards={data.plugin_cards ?? []}
          refresh={pluginsRefresh}
          privacy={privacy}
          onNavigate={onNavigate}
        />
      </div>
    );
  }
  return (
    <DataAgeProvider panId={props.panId} bucket={props.bucket} token={data} privacy={privacy}>
      <Filled {...props} />
    </DataAgeProvider>
  );
};

const Filled: React.FC<SummaryV2Props> = ({
  data,
  panId,
  bucket,
  privacy,
  themeKey,
  selectedPeriod,
  onSelectPeriod,
  onNavigate,
  sampleMode = false,
  pluginsRefresh,
  onDismissNote,
  onSyncAll,
  syncing,
  onSelectBucket,
}) => {
  const [more, setMore] = useState(savedMore);
  const [goTo, setGoTo] = useState<{ cardId: string } | null>(null);
  const scope = { panId, bucket, refreshToken: data, wanted: true };
  const contributions = useScopedReport<ContributionsResponse>({ path: "/api/contributions", ...scope });
  const realized = useScopedReport<RealizedProfitResponse>({ path: "/api/realized-profit", ...scope });
  const qs = new URLSearchParams({ bucket, filters: FILTERS });
  if (panId) qs.set("pan_id", panId);
  const breakdown = useLoaded<SummaryV2Response>(`/api/summary-v2?${qs}`, data);
  const people = breakdown.data?.people ?? [];

  const openMore = (open: boolean) => {
    setMore(open);
    try {
      localStorage.setItem(MORE_KEY, open ? "open" : "closed");
    } catch {
      // Without storage More still opens; it only isn't remembered.
    }
  };

  return (
    <div className="space-y-5">
      <UpdateNotice />
      <div className="grid grid-cols-1 gap-3 lg:grid-cols-[minmax(0,2fr)_minmax(0,3fr)] xl:grid-cols-[minmax(0,1fr)_minmax(0,2fr)]">
        <NetWorthCard
          data={data}
          privacy={privacy}
          syncing={syncing}
          sampleMode={sampleMode}
          onNavigate={onNavigate}
          onSyncAll={onSyncAll}
        />
        <NetWorthChart
          data={data}
          selectedPeriod={selectedPeriod}
          onSelectPeriod={onSelectPeriod}
          themeKey={themeKey}
          privacy={privacy}
          onNavigate={onNavigate}
        />
      </div>
      <Returns
        data={data}
        contributions={contributions}
        realized={realized}
        privacy={privacy}
        onDetails={(cardId) => {
          openMore(true);
          setGoTo({ cardId });
        }}
      />
      <Attention data={data} panId={panId} bucket={bucket} privacy={privacy} />
      {!panId && breakdown.failed && (
        <LoadError
          title="Figures by person couldn't be loaded"
          message={breakdown.failed}
          onRetry={breakdown.retry}
        />
      )}
      {!panId && !breakdown.failed && !breakdown.data && (
        <p role="status" className="text-sm text-ink-muted">
          Working out each person&apos;s figures…
        </p>
      )}
      {(people.length > 1 || breakdown.data?.no_owner_net_worth) && (
        <People
          people={people}
          noOwner={breakdown.data?.no_owner_net_worth ?? null}
          privacy={privacy}
          onOpen={(id) => onNavigate("holdings", { panId: id })}
        />
      )}
      <AssetTypes
        data={data}
        filters={breakdown.data?.asset_type_filters ?? {}}
        privacy={privacy}
        onOpen={(filter) => {
          onSelectBucket(filter);
          onNavigate("holdings");
        }}
      />
      <div className="grid grid-cols-1 items-start gap-5 xl:grid-cols-2">
        <CashflowChart data={data} themeKey={themeKey} privacy={privacy} />
        <RealizedChart report={realized} themeKey={themeKey} privacy={privacy} />
      </div>
      <HoldingList
        title="Largest holdings"
        empty="No holdings with a price yet."
        holdings={data.top_holdings ?? []}
        bars
        privacy={privacy}
        onNavigate={onNavigate}
      />
      <section aria-label="More" className="space-y-4 border-t border-rule pt-3">
        <div className="flex flex-wrap items-center gap-x-3">
          <Button
            aria-expanded={more}
            onClick={() => openMore(!more)}
            icon={more ? <ChevronDown aria-hidden /> : <ChevronRight aria-hidden />}
          >
            More
          </Button>
          <span className="text-sm text-ink-muted">
            Each sale, SIP and lump sum, US wallet, company size and sectors, biggest gains and losses, notes
            and recent activity
          </span>
        </div>
        {more && (
          <Suspense
            fallback={
              <p role="status" className="text-sm text-ink-muted">
                Loading…
              </p>
            }
          >
            <MoreCards
              data={data}
              contributions={contributions}
              realized={realized}
              panId={panId}
              bucket={bucket}
              privacy={privacy}
              pluginsRefresh={pluginsRefresh}
              onNavigate={onNavigate}
              onDismissNote={onDismissNote}
              goTo={goTo}
            />
          </Suspense>
        )}
      </section>
    </div>
  );
};
