import React, { useEffect } from "react";
import type { components } from "../../api/schema";
import { OverviewFreshness } from "../../components/overview/OverviewFreshness";
import { OverviewPluginCards, type PluginsRefresh } from "../../components/overview/OverviewPluginCards";
import { useRangedReport } from "../hooks/useRangedReport";
import { hasPrices } from "../lib/buckets";
import type { OverviewNavigate } from "../lib/navigate";
import { Contributions } from "./Contributions";
import { EquityMix } from "./EquityMix";
import { HoldingList } from "./HoldingList";
import { Realized } from "./Realized";

export interface MoreCardsProps {
  data: components["schemas"]["OverviewResponse"];
  /** The person and asset filter, as a query. */
  scope: string;
  privacy: boolean;
  pluginsRefresh?: PluginsRefresh;
  onNavigate: OverviewNavigate;
  /** The card a Details button asked for. A new object asks again. */
  goTo: { cardId: string } | null;
}

/** The rest of Summary. It loads, and asks for its own data, only once More is opened. */
const MoreCards: React.FC<MoreCardsProps> = ({
  data,
  scope,
  privacy,
  pluginsRefresh = null,
  onNavigate,
  goTo,
}) => {
  const contributions = useRangedReport<components["schemas"]["ContributionsResponse"]>(
    "put_in_details",
    `/api/contributions?${scope}`,
    data
  );
  const realized = useRangedReport<components["schemas"]["RealizedProfitResponse"]>(
    "sold_details",
    `/api/realized-profit?${scope}`,
    data
  );
  useEffect(() => {
    const card = goTo && document.getElementById(goTo.cardId);
    if (!card) return;
    card.scrollIntoView?.({ block: "start" });
    card.focus({ preventScroll: true });
  }, [goTo]);
  const lists = { privacy, onNavigate };
  const priced = hasPrices(new URLSearchParams(scope).get("bucket"));
  const up = priced ? data.top_gainers ?? [] : [];
  const down = priced ? data.top_losers ?? [] : [];
  return (
    <div className="space-y-5">
      <Realized report={realized} privacy={privacy} onNavigate={onNavigate} />
      <Contributions report={contributions} privacy={privacy} />
      <div className="grid grid-cols-1 items-start gap-5 xl:grid-cols-2">
        <EquityMix data={data} privacy={privacy} />
        {up.length > 0 && <HoldingList title="Up the most" holdings={up} {...lists} />}
        {down.length > 0 && <HoldingList title="Down the most" holdings={down} {...lists} />}
      </div>
      <OverviewPluginCards
        cards={data.plugin_cards ?? []}
        refresh={pluginsRefresh}
        privacy={privacy}
        onNavigate={onNavigate}
      />
      {priced && <OverviewFreshness data={data} onNavigate={onNavigate} />}
    </div>
  );
};

export default MoreCards;
