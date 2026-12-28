import React, { Suspense, useState } from "react";
import type { components } from "../../api/schema";
import { LoadError } from "../components/LoadError";
import { UpdateNotice } from "../../components/overview/UpdateNotice";
import { Button } from "../../components/ui";
import { ChevronDown, ChevronRight } from "../../components/ui/icons";
import { useLoaded } from "../hooks/useLoaded";
import { useRangedReport, type RangeChoice } from "../hooks/useRangedReport";
import { ASSET_BUCKETS, METAL_BUCKETS } from "../lib/buckets";
import type { OverviewPageProps as OriginalProps } from "../../pages/OverviewPage";
import type { OverviewNavigate } from "../lib/navigate";
import { AssetTypes } from "../components/AssetTypes";
import { NetWorthChart } from "../components/Charts";
import { NetWorthCard, Returns } from "../components/Headline";
import { HoldingList } from "../components/HoldingList";
import { Liquids } from "../components/Liquids";
import { DataAgeProvider } from "../components/UpdatedOn";

// Only an empty portfolio needs these.
const OverviewPluginCards = React.lazy(() =>
  import("../../components/overview/OverviewPluginCards").then((m) => ({ default: m.OverviewPluginCards }))
);
const OverviewOnboarding = React.lazy(() =>
  import("../adapted/components/overview/OverviewOnboarding").then((m) => ({ default: m.OverviewOnboarding }))
);
const OverviewSectionEmpty = React.lazy(() =>
  import("../adapted/components/overview/OverviewSectionEmpty").then((m) => ({ default: m.OverviewSectionEmpty }))
);
// Below the first screen, so they load after it.
const CashflowChart = React.lazy(() => import("../components/FlowCharts").then((m) => ({ default: m.CashflowChart })));
const RealizedChart = React.lazy(() => import("../components/FlowCharts").then((m) => ({ default: m.RealizedChart })));
const MoreCards = React.lazy(() => import("../components/MoreCards"));
const RecentActivity = React.lazy(() => import("../components/RecentActivity"));

type CashflowsResponse = components["schemas"]["CashflowsResponse"];
type ContributionsResponse = components["schemas"]["ContributionsResponse"];
type RealizedProfitResponse = components["schemas"]["RealizedProfitResponse"];
type LiquidsResponse = components["schemas"]["LiquidsResponse"];
type SummaryV2Response = components["schemas"]["SummaryV2Response"];

export interface SummaryV2Props extends Omit<
  OriginalProps,
  "onOpenManual" | "onSyncAll" | "syncing" | "onNavigate" | "selectedPeriod" | "onSelectPeriod"
> {
  /** Of the net worth chart, whose figures come with the page's own data. */
  range: RangeChoice;
  onNavigate: OverviewNavigate;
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

/** Our Summary: net worth, returns and asset types as cards and charts; the rest under More. */
export const SummaryV2: React.FC<SummaryV2Props> = (props) => {
  const { data, privacy, onNavigate, pluginsRefresh = null } = props;
  // Someone with only a bank account or a loan has a net worth to show.
  const empty = data.holdings_count === 0 && data.recent_events.length === 0 && !data.bank && !data.loans;
  if (empty) {
    const onlyThisView =
      props.bucket !== "all" || props.sampleMode || (Boolean(props.panId) && props.hasAccounts);
    return (
      <div className="space-y-5">
        {onlyThisView ? (
          <>
            <UpdateNotice />
            <OverviewSectionEmpty data={data} bucket={props.bucket} />
          </>
        ) : (
          <OverviewOnboarding
            data={data}
            launchMode={props.launchMode ?? "web"}
            onOpenBackups={props.onOpenBackups}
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
  range,
  onNavigate,
  pluginsRefresh,
  onSelectBucket,
}) => {
  const [more, setMore] = useState(savedMore);
  const [goTo, setGoTo] = useState<{ cardId: string } | null>(null);
  const scope = new URLSearchParams({ bucket });
  if (panId) scope.set("pan_id", panId);
  // Each panel asks for its own dates. The server works the same ones out only once.
  const contributions = useRangedReport<ContributionsResponse>("put_in", `/api/contributions?${scope}`, data);
  const realized = useRangedReport<RealizedProfitResponse>("sold", `/api/realized-profit?${scope}`, data);
  const soldByYear = useRangedReport<RealizedProfitResponse>("sold_by_year", `/api/realized-profit?${scope}`, data);
  const cashflows = useRangedReport<CashflowsResponse>("cash_flows", `/api/cashflows?${scope}`, data);
  const qs = new URLSearchParams({ bucket, filters: FILTERS });
  if (panId) qs.set("pan_id", panId);
  const breakdown = useLoaded<SummaryV2Response>(`/api/summary-v2?${qs}`, data);
  // Bank balances have no asset type, so under a filter the section wouldn't add up.
  const liquids = useLoaded<LiquidsResponse>(
    bucket === "all" ? `/api/liquids${panId ? `?pan_id=${encodeURIComponent(panId)}` : ""}` : null,
    data
  );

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
        <NetWorthCard data={data} panId={panId} privacy={privacy} />
        <NetWorthChart
          data={data}
          range={range}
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
      {bucket === "all" && <Liquids report={liquids} privacy={privacy} />}
      {!panId && breakdown.failed && (
        <LoadError
          title="Asset type details couldn't be loaded"
          message={breakdown.failed}
          onRetry={breakdown.retry}
        />
      )}
      <AssetTypes
        data={data}
        breakdown={breakdown}
        privacy={privacy}
        onNavigate={onNavigate}
        onSelectBucket={onSelectBucket}
      />
      <div className="grid grid-cols-1 items-start gap-5 xl:grid-cols-2">
        <Suspense fallback={<div className="h-64" />}>
          <CashflowChart report={cashflows} themeKey={themeKey} privacy={privacy} />
          <RealizedChart report={soldByYear} themeKey={themeKey} privacy={privacy} />
        </Suspense>
      </div>
      <HoldingList
        title="Largest holdings"
        empty="No holdings with a price yet."
        holdings={data.top_holdings ?? []}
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
            Each sale, SIP and lump sum, company size and sectors, and biggest gains and losses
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
              scope={scope.toString()}
              privacy={privacy}
              pluginsRefresh={pluginsRefresh}
              onNavigate={onNavigate}
              goTo={goTo}
            />
          </Suspense>
        )}
      </section>
      <Suspense fallback={null}>
        <RecentActivity events={data.recent_events} privacy={privacy} onNavigate={onNavigate} />
      </Suspense>
    </div>
  );
};
