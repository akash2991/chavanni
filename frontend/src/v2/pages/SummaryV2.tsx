import React, { Suspense } from "react";
import type { components } from "../../api/schema";
import { LoadError } from "../components/LoadError";
import { useLoaded } from "../hooks/useLoaded";
import { useRangedReport, type RangeChoice } from "../hooks/useRangedReport";
import { EVERY_BUCKET } from "../lib/buckets";
import type { OverviewPageProps as OriginalProps } from "../../pages/OverviewPage";
import type { OverviewNavigate } from "../lib/navigate";
import { AssetTypes } from "../components/AssetTypes";
import { NetWorthChart } from "../components/Charts";
import { Flows, useMore } from "../components/Flows";
import { hasPutIn, NetWorthCard, SoldAndPutIn } from "../components/Headline";
import { DataAgeProvider } from "../components/UpdatedOn";
import { SectionStrip } from "../components/SectionStrip";
import { useSection } from "../lib/section";

const PARTS = ["own", "money", "more"] as const;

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
// Asks the server first, so it always comes after the rest.
const UpdateLine = React.lazy(() =>
  import("../../components/overview/UpdateNotice").then((m) => ({ default: m.UpdateNotice }))
);
const UpdateNotice: React.FC = () => (
  <Suspense fallback={null}>
    <UpdateLine />
  </Suspense>
);
const PlanBlock = React.lazy(() => import("../components/planning/PlanBlock").then((m) => ({ default: m.PlanBlock })));
const NetWorthByYear = React.lazy(() => import("../components/NetWorthByYear").then((m) => ({ default: m.NetWorthByYear })));
type ContributionsResponse = components["schemas"]["ContributionsResponse"];
type RealizedProfitResponse = components["schemas"]["RealizedProfitResponse"];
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
  onDataChanged: () => Promise<void>;
}

/** Our Summary: net worth with its returns and chart, what it is made of, then the money that moved; the rest under More. */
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
  const more = useMore();
  const scope = new URLSearchParams({ bucket });
  if (panId) scope.set("pan_id", panId);
  // Each panel asks for its own dates. The server works the same ones out only once.
  const contributions = useRangedReport<ContributionsResponse>("put_in", `/api/contributions?${scope}`, data);
  const realized = useRangedReport<RealizedProfitResponse>("sold", `/api/realized-profit?${scope}`, data);
  const qs = new URLSearchParams({ bucket, filters: EVERY_BUCKET });
  if (panId) qs.set("pan_id", panId);
  const breakdown = useLoaded<SummaryV2Response>(`/api/summary-v2?${qs}`, data);
  const [part, setPart] = useSection("overview", PARTS);

  return (
    <div className="space-y-6">
      <UpdateNotice />
      <div className="grid grid-cols-1 gap-3 lg:grid-cols-[minmax(0,2fr)_minmax(0,3fr)] xl:grid-cols-[minmax(0,1fr)_minmax(0,2fr)]">
        <NetWorthCard data={data} bucket={bucket} panId={panId} privacy={privacy} />
        <NetWorthChart
          data={data}
          bucket={bucket}
          range={range}
          themeKey={themeKey}
          privacy={privacy}
          onNavigate={onNavigate}
          byYear={(control) => (
            <Suspense fallback={<div className="h-80" />}>
              <NetWorthByYear panId={panId} refreshToken={data} themeKey={themeKey} privacy={privacy} control={control} />
            </Suspense>
          )}
        />
      </div>
      <SectionStrip
        level="inner"
        label="Parts of Summary"
        current={part}
        onChoose={setPart}
        items={[
          { value: "own", label: "What you own" },
          { value: "money", label: "Money in and out" },
          { value: "more", label: "More" },
        ]}
      />
      {part === "own" && (
        <Suspense fallback={null}>
          <PlanBlock place="overview" privacy={privacy} />
        </Suspense>
      )}
      {part === "own" && !panId && breakdown.failed && (
        <LoadError
          title="What each type and asset is made of couldn't be loaded"
          message={breakdown.failed}
          onRetry={breakdown.retry}
        />
      )}
      {part === "own" && (
        <AssetTypes
          data={data}
          breakdown={breakdown}
          privacy={privacy}
          onNavigate={onNavigate}
          onSelectBucket={onSelectBucket}
        />
      )}
      {part !== "own" && <Flows
        part={part}
        data={data}
        scope={scope.toString()}
        more={more}
        putIn={hasPutIn(contributions)}
        themeKey={themeKey}
        privacy={privacy}
        pluginsRefresh={pluginsRefresh}
        onNavigate={onNavigate}
        beside={<SoldAndPutIn contributions={contributions} realized={realized} privacy={privacy} onDetails={(cardId) => {
          setPart("more");
          more.openAt(cardId);
        }} />}
      />}
    </div>
  );
};
