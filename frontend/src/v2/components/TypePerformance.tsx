import React from "react";
import type { components } from "../../api/schema";
import type { PluginsRefresh } from "../../components/overview/OverviewPluginCards";
import { useLoaded } from "../hooks/useLoaded";
import { useRangedReport, type RangedReport } from "../hooks/useRangedReport";
import { EVERY_BUCKET } from "../lib/buckets";
import type { OverviewNavigate } from "../lib/navigate";
import { AssetTypes } from "./AssetTypes";
import { NetWorthChart } from "./Charts";
import { Deposits } from "./Deposits";
import { Flows, useMore } from "./Flows";
import { hasPutIn, SoldAndPutIn } from "./Headline";
import { Jewellery } from "./Jewellery";
import { LoadError } from "./LoadError";

type Overview = components["schemas"]["OverviewResponse"];

interface Props {
  bucket: string;
  panId: string;
  overview: RangedReport<Overview>;
  themeKey: string;
  privacy: boolean;
  pluginsRefresh?: PluginsRefresh;
  onNavigate: OverviewNavigate;
  onSelectBucket: (bucket: string) => void;
}

/** One asset type over time: its value and growth, the money that went in and came out, and its sales. */
const TypePerformance: React.FC<Props> = (props) => {
  const { data, failed, retry } = props.overview;
  if (failed) return <LoadError title="Performance couldn't be loaded" message={failed} onRetry={retry} />;
  if (!data) {
    return (
      <p role="status" className="text-sm text-ink-muted">
        Loading…
      </p>
    );
  }
  return <Filled {...props} data={data} />;
};

const Filled: React.FC<Props & { data: Overview }> = ({
  data, bucket, panId, overview, themeKey, privacy, pluginsRefresh, onNavigate, onSelectBucket,
}) => {
  const more = useMore();
  const scope = new URLSearchParams({ bucket });
  if (panId) scope.set("pan_id", panId);
  const contributions = useRangedReport<components["schemas"]["ContributionsResponse"]>("put_in", `/api/contributions?${scope}`, data);
  const realized = useRangedReport<components["schemas"]["RealizedProfitResponse"]>("sold", `/api/realized-profit?${scope}`, data);
  const manyParts = Math.max(data.investment_rows.length, data.asset_rows.length) > 1;
  const breakdown = useLoaded<components["schemas"]["SummaryV2Response"]>(
    manyParts ? `/api/summary-v2?${scope}&filters=${EVERY_BUCKET}` : null,
    data
  );
  return (
    <div className="space-y-5">
      {bucket === "fixed" && (
        <Deposits panId={panId} refreshToken={data} themeKey={themeKey} privacy={privacy} onNavigate={onNavigate} />
      )}
      {(bucket === "metals" || bucket === "gold") && <Jewellery panId={panId} refreshToken={data} privacy={privacy} />}
      <div className="grid grid-cols-1 gap-3 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <div aria-busy={overview.loading} className={`min-w-0 only:col-span-full ${overview.loading ? "opacity-60" : ""}`}>
          <NetWorthChart ofType data={data} bucket={bucket} range={overview} themeKey={themeKey} privacy={privacy} onNavigate={onNavigate} />
        </div>
        <SoldAndPutIn contributions={contributions} realized={realized} privacy={privacy} onDetails={more.openAt} />
      </div>
      {manyParts && (
        <AssetTypes
          within={bucket}
          data={data}
          breakdown={breakdown}
          privacy={privacy}
          onNavigate={onNavigate}
          onSelectBucket={onSelectBucket}
        />
      )}
      <Flows
        data={data}
        scope={scope.toString()}
        more={more}
        putIn={hasPutIn(contributions)}
        themeKey={themeKey}
        privacy={privacy}
        pluginsRefresh={pluginsRefresh}
        onNavigate={onNavigate}
      />
    </div>
  );
};

export default TypePerformance;
