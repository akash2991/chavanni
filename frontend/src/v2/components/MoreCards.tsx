import React, { useEffect } from "react";
import type { components } from "../../api/schema";
import { OverviewFreshness } from "../../components/overview/OverviewFreshness";
import { OverviewMarginNotes } from "../../components/overview/OverviewMarginNotes";
import { OverviewPluginCards, type PluginsRefresh } from "../../components/overview/OverviewPluginCards";
import { OverviewRecentActivity } from "../../components/overview/OverviewRecentActivity";
import type { ScopedReport } from "../../hooks/useScopedReport";
import type { OverviewNavigate } from "../../lib/overview";
import { Contributions } from "./Contributions";
import { EquityMix } from "./EquityMix";
import { HoldingList } from "./HoldingList";
import { Realized } from "./Realized";
import { UsWallet } from "./UsWallet";

export interface MoreCardsProps {
  data: components["schemas"]["OverviewResponse"];
  contributions: ScopedReport<components["schemas"]["ContributionsResponse"]>;
  realized: ScopedReport<components["schemas"]["RealizedProfitResponse"]>;
  panId: string;
  bucket: string;
  privacy: boolean;
  pluginsRefresh?: PluginsRefresh;
  onNavigate: OverviewNavigate;
  onDismissNote: (noteKey: string, action: "dismiss" | "snooze") => void;
  /** The card a Details button asked for. A new object asks again. */
  goTo: { cardId: string } | null;
}

/** The rest of Summary. It loads, and asks for its own data, only once More is opened. */
const MoreCards: React.FC<MoreCardsProps> = ({
  data,
  contributions,
  realized,
  panId,
  bucket,
  privacy,
  pluginsRefresh = null,
  onNavigate,
  onDismissNote,
  goTo,
}) => {
  useEffect(() => {
    const card = goTo && document.getElementById(goTo.cardId);
    if (!card) return;
    card.scrollIntoView?.({ block: "start" });
    card.focus({ preventScroll: true });
  }, [goTo]);
  const lists = { privacy, onNavigate };
  return (
    <div className="space-y-5">
      <Realized report={realized} privacy={privacy} onNavigate={onNavigate} />
      <Contributions report={contributions} privacy={privacy} />
      <UsWallet panId={panId} bucket={bucket} refreshToken={data} privacy={privacy} />
      <div className="grid grid-cols-1 items-start gap-5 xl:grid-cols-2">
        <HoldingList
          title="Largest holdings"
          empty="No holdings with a price yet."
          holdings={data.top_holdings ?? []}
          {...lists}
        />
        <OverviewMarginNotes
          data={data}
          privacy={privacy}
          onDismissNote={onDismissNote}
          onNavigate={onNavigate}
        />
        <HoldingList
          title="Up the most"
          empty="Nothing with a known cost is up."
          holdings={data.top_gainers ?? []}
          {...lists}
        />
        <HoldingList
          title="Down the most"
          empty="Nothing with a known cost is down."
          holdings={data.top_losers ?? []}
          {...lists}
        />
        <EquityMix data={data} privacy={privacy} />
      </div>
      <OverviewPluginCards
        cards={data.plugin_cards ?? []}
        refresh={pluginsRefresh}
        privacy={privacy}
        onNavigate={onNavigate}
      />
      <OverviewRecentActivity data={data} privacy={privacy} onNavigate={onNavigate} />
      <OverviewFreshness data={data} onNavigate={onNavigate} />
    </div>
  );
};

export default MoreCards;
