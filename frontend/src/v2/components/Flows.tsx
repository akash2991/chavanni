import React, { Suspense, useState } from "react";
import type { components } from "../../api/schema";
import { Button, SegmentedControl } from "../../components/ui";
import { ChevronDown, ChevronRight } from "../../components/ui/icons";
import type { PluginsRefresh } from "../../components/overview/OverviewPluginCards";
import { useRangedReport } from "../hooks/useRangedReport";
import { useRemembered } from "../hooks/useRemembered";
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
  themeKey: string;
  privacy: boolean;
  pluginsRefresh?: PluginsRefresh;
  onNavigate: OverviewNavigate;
  /** The figures the chart belongs with, to its left. */
  beside?: React.ReactNode;
}> = ({ data, scope, more, themeKey, privacy, pluginsRefresh, onNavigate, beside }) => {
  // Each panel asks for its own dates. The server works the same ones out only once.
  const cashflows = useRangedReport<components["schemas"]["CashflowsResponse"]>("cash_flows", `/api/cashflows?${scope}`, data);
  const soldByYear = useRangedReport<components["schemas"]["RealizedProfitResponse"]>("sold_by_year", `/api/realized-profit?${scope}`, data);
  const [chosen, setChosen] = useRemembered("money_chart", ["flows", "sold"], "flows");
  // Without a sale there is nothing to switch to.
  const anySold = soldByYear.data?.range.data_from !== null;
  const control = anySold && (
    <SegmentedControl
      label="Money chart"
      size="sm"
      value={chosen}
      onValueChange={setChosen}
      items={[{ value: "flows", label: "In and out" }, { value: "sold", label: "Realized profit" }]}
    />
  );
  const chart = (
    <Suspense fallback={<div className="h-80" />}>
      {anySold && chosen === "sold" ? (
        <RealizedChart report={soldByYear} themeKey={themeKey} privacy={privacy} control={control} />
      ) : (
        <CashflowChart report={cashflows} overview={data} themeKey={themeKey} privacy={privacy} control={control} />
      )}
    </Suspense>
  );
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
      <section aria-label="More" className="space-y-4 border-t border-rule pt-3">
        <div className="flex flex-wrap items-center gap-x-3">
          <Button
            aria-expanded={more.open}
            onClick={() => more.show(!more.open)}
            icon={more.open ? <ChevronDown aria-hidden /> : <ChevronRight aria-hidden />}
          >
            More
          </Button>
          <span className="text-sm text-ink-muted">
            Each sale, SIP and lump sum, company size and sectors, and biggest gains and losses
          </span>
        </div>
        {more.open && (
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
        )}
      </section>
    </>
  );
};
