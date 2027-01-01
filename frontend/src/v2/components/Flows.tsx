import React, { Suspense, useState } from "react";
import type { components } from "../../api/schema";
import { Button, SegmentedControl } from "../../components/ui";
import { ChevronDown, ChevronRight } from "../../components/ui/icons";
import type { PluginsRefresh } from "../../components/overview/OverviewPluginCards";
import { useRangedReport } from "../hooks/useRangedReport";
import { useRemembered } from "../hooks/useRemembered";
import { hasPrices } from "../lib/buckets";
import type { OverviewNavigate } from "../lib/navigate";

// Below the first screen, so they load after it.
const CashflowChart = React.lazy(() => import("./FlowCharts").then((m) => ({ default: m.CashflowChart })));
const RealizedChart = React.lazy(() => import("./FlowCharts").then((m) => ({ default: m.RealizedChart })));
const MoreCards = React.lazy(() => import("./MoreCards"));

const MORE_KEY = "chavanni_summary_more";

function savedMore(): boolean {
  try {
    return localStorage.getItem(MORE_KEY) === "open";
  } catch {
    return false;
  }
}

/** "Each sale, company size and how old the prices are" */
const listed = (names: string[]) => {
  const text = new Intl.ListFormat("en-GB").format(names);
  return text.charAt(0).toUpperCase() + text.slice(1);
};

/** Whether More is open, which this browser remembers, and the card in it to go to. */
export function useMore() {
  const [open, setOpen] = useState(savedMore);
  const [goTo, setGoTo] = useState<{ cardId: string } | null>(null);
  const show = (next: boolean) => {
    setOpen(next);
    try {
      localStorage.setItem(MORE_KEY, next ? "open" : "closed");
    } catch {
      // Without storage More still opens; it only isn't remembered.
    }
  };
  const openAt = (cardId: string) => {
    show(true);
    setGoTo({ cardId });
  };
  return { open, show, goTo, openAt };
}

/** Money put in and taken out or realized profit by year, in one chart, and More: under Summary and each asset type's Performance. */
export const Flows: React.FC<{
  data: components["schemas"]["OverviewResponse"];
  /** The person and asset filter, as a query. */
  scope: string;
  more: ReturnType<typeof useMore>;
  /** Whether there is any SIP or lump sum for More to show. */
  putIn: boolean;
  themeKey: string;
  privacy: boolean;
  pluginsRefresh?: PluginsRefresh;
  onNavigate: OverviewNavigate;
  /** The figures the chart belongs with, to its left. */
  beside?: React.ReactNode;
  /** On a page that shows one part at a time: the chart, or what is under More without its button. */
  part?: "money" | "more";
}> = ({ data, scope, more, putIn, themeKey, privacy, pluginsRefresh, onNavigate, beside, part }) => {
  // Each panel asks for its own dates. The server works the same ones out only once.
  const cashflows = useRangedReport<components["schemas"]["CashflowsResponse"]>("cash_flows", `/api/cashflows?${scope}`, data);
  const soldByYear = useRangedReport<components["schemas"]["RealizedProfitResponse"]>("sold_by_year", `/api/realized-profit?${scope}`, data);
  const [chosen, setChosen] = useRemembered("money_chart", ["flows", "sold"], "flows");
  // Without both there is nothing to switch between, and without either there is no chart.
  const anySold = soldByYear.data?.range.data_from !== null;
  const anyFlow = cashflows.data?.range.data_from !== null || cashflows.data.us_cashflow_errors.length > 0;
  const priced = hasPrices(new URLSearchParams(scope).get("bucket"));
  const inMore = [
    soldByYear.data?.range.data_from && "each sale",
    putIn && "SIP and lump sum",
    data.market_cap_eligible_count > 0 && "company size",
    data.market_cap_eligible_count > 0 && "sectors",
    priced && (data.top_gainers?.length || data.top_losers?.length) && "biggest gains and losses",
    (data.plugin_cards?.length ?? 0) > 0 && "cards from extensions",
    priced && "how old the prices are",
  ].filter((name): name is string => Boolean(name));
  const control = anySold && anyFlow && (
    <SegmentedControl
      label="Money chart"
      size="sm"
      value={chosen}
      onValueChange={setChosen}
      items={[{ value: "flows", label: "In and out" }, { value: "sold", label: "Realized profit" }]}
    />
  );
  const chart = (anySold || anyFlow) && (
    <Suspense fallback={<div className="h-80" />}>
      {anySold && (chosen === "sold" || !anyFlow) ? (
        <RealizedChart report={soldByYear} themeKey={themeKey} privacy={privacy} control={control} />
      ) : (
        <CashflowChart report={cashflows} overview={data} themeKey={themeKey} privacy={privacy} control={control} />
      )}
    </Suspense>
  );
  const cards = (
    <Suspense
      fallback={
        <p role="status" className="text-sm text-ink-muted">
          Loading…
        </p>
      }
    >
      <MoreCards
        data={data}
        scope={scope}
        privacy={privacy}
        pluginsRefresh={pluginsRefresh}
        onNavigate={onNavigate}
        goTo={more.goTo}
      />
    </Suspense>
  );
  if (part === "more") {
    return inMore.length > 0 ? (
      <section aria-label="More" className="space-y-4">{cards}</section>
    ) : (
      <p className="text-sm text-ink-muted">Nothing more to show for this.</p>
    );
  }
  return (
    <>
      {beside ? (
        <div className="grid grid-cols-1 gap-3 lg:grid-cols-[minmax(0,2fr)_minmax(0,3fr)] xl:grid-cols-[minmax(0,1fr)_minmax(0,2fr)]">
          {beside}
          {chart}
        </div>
      ) : (
        chart
      )}
      {!part && inMore.length > 0 && <section aria-label="More" className="space-y-4 border-t border-rule pt-3">
        <div className="flex flex-wrap items-center gap-x-3">
          <Button
            aria-expanded={more.open}
            onClick={() => more.show(!more.open)}
            icon={more.open ? <ChevronDown aria-hidden /> : <ChevronRight aria-hidden />}
          >
            More
          </Button>
          <span className="text-sm text-ink-muted">
            {listed(inMore)}
          </span>
        </div>
        {more.open && cards}
      </section>}
    </>
  );
};
