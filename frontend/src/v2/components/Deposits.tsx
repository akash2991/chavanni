import type { EChartsOption } from "echarts";
import React, { useMemo } from "react";
import type { components } from "../../api/schema";
import { LedgerChart } from "../../charts/LedgerChart";
import type { ChartTokens } from "../../charts/theme";
import { Button } from "../../components/ui";
import { formatDayMonth } from "../../lib/istDate";
import { useLoaded } from "../hooks/useLoaded";
import { fmtCompactInr } from "../lib/compact";
import { fromRupees, rupeeSymbol, tableRupees, useCurrency } from "../lib/currency";
import { amountAxis, barTooltip, nameAxis } from "../lib/moneyBars";
import type { OverviewNavigate } from "../lib/navigate";
import { monthLabel } from "./bank/bankShared";
import { count, shortMonth } from "./bank/bankText";
import { Figure, FigureCard, Part } from "./FigureCard";
import { LoadError } from "./LoadError";
import { ShortMoney } from "./money/ShortMoney";

type Plan = components["schemas"]["DepositsResponse"];

const NAME = "When deposits mature";

const Maturing: React.FC<{ plan: Plan; themeKey: string; privacy: boolean }> = ({ plan, themeKey, privacy }) => {
  const view = useCurrency();
  const { by, periods } = plan;
  const option = useMemo(
    () => (tokens: ChartTokens): EChartsOption => ({
      ...barTooltip(tokens, privacy, view),
      grid: { left: 8, right: 20, top: 24, bottom: 8, containLabel: true },
      xAxis: nameAxis(
        tokens,
        periods.map(({ period }, i) =>
          by === "year" ? period : i === 0 || period.endsWith("-01") ? `${shortMonth(period)}\n${period.slice(0, 4)}` : shortMonth(period)
        )
      ),
      yAxis: amountAxis(tokens, privacy, view),
      series: [
        {
          name: "Comes back",
          type: "bar",
          barMaxWidth: 34,
          itemStyle: { color: tokens.main, borderRadius: [4, 4, 0, 0] },
          data: periods.map((p) => fromRupees(Number(p.amount ?? 0), view)),
          label: {
            show: true, position: "top", color: tokens.ink, fontSize: 10, minMargin: 10,
            formatter: ({ dataIndex }) => (periods[dataIndex].count > 0 ? fmtCompactInr(Number(periods[dataIndex].amount), privacy, view) : ""),
          },
          labelLayout: { hideOverlap: true },
        },
      ],
    }),
    [by, periods, privacy, view]
  );
  const left = [
    plan.at_balance > 0 && `${count(plan.at_balance, "deposit")} at today's balance: what the bank will pay isn't saved.`,
    plan.undated > 0 && `${count(plan.undated, "deposit")} not here: no maturity date is saved.`,
  ].filter(Boolean);
  return (
    <div className="min-w-0">
      <LedgerChart
        title={NAME}
        subtitle={`What comes back each ${by}`}
        ariaSummary={`Bar chart of what deposits pay back in each ${by} they mature in.`}
        height={236}
        headingLevel={2}
        themeKey={`${themeKey}-deposits-${privacy}`}
        buildOption={option}
        emptyMessage="No deposit has a maturity date to come."
        tableHeaders={[by === "year" ? "Year" : "Month", `Comes back (${rupeeSymbol(view)})`, "Deposits"]}
        tableRows={periods.map((p) => [
          by === "year" ? p.period : monthLabel(p.period),
          p.amount === null ? "—" : tableRupees(p.amount, privacy, view),
          p.count,
        ])}
      />
      {left.length > 0 && <p className="mt-1.5 text-sm text-ink-muted">{left.join(" ")}</p>}
      {plan.overdue > 0 && (
        <p className="text-sm text-warning">
          {count(plan.overdue, "deposit has", "deposits have")} matured but {plan.overdue === 1 ? "is" : "are"} still open here.
        </p>
      )}
    </div>
  );
};

/** Fixed deposits still open: the next to mature, their interest, and what comes back when. Nothing without one. */
export const Deposits: React.FC<{
  panId: string;
  refreshToken: unknown;
  themeKey: string;
  privacy: boolean;
  onNavigate: OverviewNavigate;
}> = ({ panId, refreshToken, themeKey, privacy, onNavigate }) => {
  const { data: plan, failed, retry } = useLoaded<Plan>(`/api/deposits?${new URLSearchParams(panId ? { pan_id: panId } : {})}`, refreshToken);
  if (failed) return <LoadError title={`${NAME} couldn't be loaded`} message={failed} onRetry={retry} />;
  if (!plan || plan.count === 0) return null;
  const { next } = plan;
  return (
    <div className="grid grid-cols-1 gap-3 lg:grid-cols-[minmax(0,1fr)_minmax(0,2fr)]">
      <FigureCard
        label="Next deposit to mature"
        figure={<Figure><ShortMoney reach value={next?.amount ?? null} privacy={privacy} /></Figure>}
      >
        {next ? (
          <div className="text-sm">
            <p className="font-semibold">
              {formatDayMonth(next.matures)}, {next.days === 0 ? "today" : `in ${count(next.days, "day")}`}
            </p>
            <Button
              variant="link"
              size="sm"
              className="h-auto! min-h-7 whitespace-normal! text-left"
              onClick={() => onNavigate("holdings", { instrumentId: next.instrument_id })}
            >
              {next.name}
            </Button>
            {!next.amount_known && <p className="text-ink-muted">Today&apos;s balance; it will pay more with interest.</p>}
          </div>
        ) : (
          <p className="text-sm text-ink-muted">No deposit has a maturity date to come.</p>
        )}
        <Part label="Average interest rate">
          <Figure>{plan.average_rate_pct === null ? "—" : `${plan.average_rate_pct}%`}</Figure>
          <p className="text-sm text-ink-muted">
            A year, larger deposits counting for more
            {plan.without_rate > 0 && `. Rate not known for ${count(plan.without_rate, "deposit")}`}
          </p>
        </Part>
      </FigureCard>
      <Maturing plan={plan} themeKey={themeKey} privacy={privacy} />
    </div>
  );
};
