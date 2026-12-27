import React from "react";
import type { components } from "../api/schema";
import type { OverviewNavigate } from "../lib/overview";
import { OverviewAllocation } from "../components/overview/OverviewAllocation";
import { OverviewAllocationTable } from "../components/overview/OverviewAllocationTable";
import { OverviewContributions } from "../components/overview/OverviewContributions";
import { OverviewFreshness } from "../components/overview/OverviewFreshness";
import { OverviewHero } from "../components/overview/OverviewHero";
import { OverviewMarginNotes } from "../components/overview/OverviewMarginNotes";
import { OverviewMoneyStrip } from "../components/overview/OverviewMoneyStrip";
import { OverviewMovers } from "../components/overview/OverviewMovers";
import { OverviewOnboarding } from "../components/overview/OverviewOnboarding";
import { OverviewPerformanceChart } from "../components/overview/OverviewPerformanceChart";
import { OverviewPluginCards, type PluginsRefresh } from "../components/overview/OverviewPluginCards";
import { OverviewRealized } from "../components/overview/OverviewRealized";
import { OverviewRecentActivity } from "../components/overview/OverviewRecentActivity";
import { OverviewTopHoldings } from "../components/overview/OverviewTopHoldings";
import { OverviewUsWallet } from "../components/overview/OverviewUsWallet";
import { UpdateNotice } from "../components/overview/UpdateNotice";
import { useScopedReport } from "../hooks/useScopedReport";

type OverviewResponse = components["schemas"]["OverviewResponse"];
type ContributionsResponse = components["schemas"]["ContributionsResponse"];
type RealizedProfitResponse = components["schemas"]["RealizedProfitResponse"];

export interface OverviewPageProps {
  data: OverviewResponse;
  panId: string;
  bucket: string;
  privacy: boolean;
  themeKey: string;
  selectedPeriod: string;
  onSelectPeriod: (period: string) => void;
  onNavigate: OverviewNavigate;
  onOpenManual: () => void;
  sampleMode?: boolean;
  pluginsRefresh?: PluginsRefresh;
  launchMode?: "start" | "web";
  onOpenBackups?: () => void;
  onEnterSample: () => Promise<void> | void;
  onDismissNote: (noteKey: string, action: "dismiss" | "snooze") => void;
  onSyncAll: () => void;
  syncing: boolean;
}

export const OverviewPage: React.FC<OverviewPageProps> = ({
  data,
  panId,
  bucket,
  privacy,
  themeKey,
  selectedPeriod,
  onSelectPeriod,
  onNavigate,
  onOpenManual,
  sampleMode = false,
  pluginsRefresh = null,
  launchMode = "web",
  onOpenBackups,
  onEnterSample,
  onDismissNote,
  onSyncAll,
  syncing,
}) => {
  const empty = data.holdings_count === 0 && data.recent_events.length === 0;
  const scope = { panId, bucket, refreshToken: data, wanted: !empty };
  const contributions = useScopedReport<ContributionsResponse>({ path: "/api/contributions", ...scope });
  const realized = useScopedReport<RealizedProfitResponse>({ path: "/api/realized-profit", ...scope });

  if (empty) {
    return (
      <div className="space-y-5">
        <OverviewOnboarding
          data={data}
          launchMode={launchMode}
          onOpenBackups={onOpenBackups}
          onNavigate={onNavigate}
          onOpenManual={onOpenManual}
          onEnterSample={onEnterSample}
        />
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
    <div className="space-y-5">
      <UpdateNotice />
      <OverviewHero
        data={data}
        privacy={privacy}
        syncing={syncing}
        sampleMode={sampleMode}
        onNavigate={onNavigate}
        onSyncAll={onSyncAll}
      >
        <OverviewMoneyStrip contributions={contributions} realized={realized} privacy={privacy} />
      </OverviewHero>
      <OverviewFreshness data={data} onNavigate={onNavigate} />
      <OverviewUsWallet panId={panId} bucket={bucket} refreshToken={data} privacy={privacy} />
      <div className="grid grid-cols-1 xl:grid-cols-[minmax(0,1fr)_264px] gap-7 items-start">
        <div className="space-y-5 min-w-0">
          <OverviewPerformanceChart
            series={data.twr_series}
            benchmarkLabel={data.benchmark_label}
            selectedPeriod={selectedPeriod}
            onSelectPeriod={onSelectPeriod}
            themeKey={themeKey}
            privacy={privacy}
          />
          <OverviewRealized report={realized} privacy={privacy} onNavigate={onNavigate} />
          <OverviewContributions report={contributions} privacy={privacy} />
          <OverviewAllocation
            data={data}
            privacy={privacy}
            themeKey={themeKey}
            syncing={syncing}
            sampleMode={sampleMode}
            onSyncAll={onSyncAll}
          />
          <OverviewPluginCards
            cards={data.plugin_cards ?? []}
            refresh={pluginsRefresh}
            privacy={privacy}
            onNavigate={onNavigate}
          />
          <OverviewTopHoldings data={data} privacy={privacy} themeKey={themeKey} onNavigate={onNavigate} />
          <OverviewMovers data={data} privacy={privacy} onNavigate={onNavigate} />
          <OverviewAllocationTable data={data} privacy={privacy} />
          <OverviewRecentActivity data={data} privacy={privacy} onNavigate={onNavigate} />
        </div>
        <OverviewMarginNotes
          data={data}
          privacy={privacy}
          onDismissNote={onDismissNote}
          onNavigate={onNavigate}
        />
      </div>
    </div>
  );
};
