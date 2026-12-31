import React, { useMemo } from "react";
import type { components } from "../../api/schema";
import { LedgerChart } from "../../charts/LedgerChart";
import type { ChartTokens } from "../../charts/theme";
import { SegmentedControl } from "../../components/ui";
import { useMediaQuery } from "../../hooks/useMediaQuery";
import { useLoaded } from "../hooks/useLoaded";
import { useRemembered } from "../hooks/useRemembered";
import { lastInInk } from "../adapted/lib/overviewCharts";
import { fmtCompact } from "../lib/compact";
import { fromRupees, pastAmountsNote, rupeeSymbol, rupeesShownIn, tableRupees, useCurrency } from "../lib/currency";
import { yearBar } from "../lib/yearlyWorth";
import { LoadError } from "./LoadError";

type Answer = components["schemas"]["YearlyWorthResponse"];

const NAME = "Net worth by year";
const KINDS = [{ value: "calendar", label: "Calendar year" }, { value: "financial", label: "Financial year" }] as const;
const SPANS = [{ value: "5", label: "5 years" }, { value: "all", label: "All" }] as const;
const FEW_YEARS = 5;

/** Net worth at the end of each calendar or financial year, with what the year added on top of the one before. */
export const NetWorthByYear: React.FC<{ panId: string; refreshToken: unknown; themeKey: string; privacy: boolean; control: React.ReactNode }> = ({
  panId, refreshToken, themeKey, privacy, control,
}) => {
  const view = useCurrency();
  const [span, setSpan] = useRemembered("net_worth_years", ["5", "all"], "5");
  const [kind, setKind] = useRemembered("net_worth_year_kind", ["calendar", "financial"], "calendar");
  const scope = new URLSearchParams({ kind });
  if (panId) scope.set("pan_id", panId);
  const { data, failed, retry } = useLoaded<Answer>(`/api/net-worth-by-year?${scope}`, refreshToken);
  const years = useMemo(() => {
    const all = (data?.years ?? []).map((y, i, list) => {
      const last = i > 0 ? list[i - 1].net_worth : null;
      return { ...y, label: y.year === data?.current_year ? `${y.year} so far` : y.year, bar: yearBar(y, last === null ? null : Number(last)) };
    });
    return span === "all" ? all : all.slice(-FEW_YEARS);
  }, [data, span]);
  // On a phone more bars than this leave no room for amounts: a tap and the table have them.
  const phone = useMediaQuery("(max-width: 639px)");
  const labelled = !phone || years.length <= FEW_YEARS;
  const joined = years.some((y) => Number(y.first_counted) !== 0);
  const option = useMemo(
    () => (tokens: ChartTokens) => {
      const currency = rupeesShownIn(view);
      const short = (rupees: number) => fmtCompact(fromRupees(rupees, view), privacy, currency);
      const signed = (rupees: number) => `${rupees < 0 ? "−" : "+"}${short(Math.abs(rupees))}`;
      const piece = (name: string, color: string, value: (y: (typeof years)[number]) => number | null, faded = false) => ({
        name,
        type: "bar" as const,
        stack: "worth",
        barMaxWidth: 44,
        itemStyle: { color, opacity: faded ? 0.45 : 1, borderRadius: name === "Added" ? [4, 4, 0, 0] : 0 },
        data: years.map((y) => {
          const own = value(y);
          return own === null ? null : fromRupees(own, view);
        }),
      });
      return {
        tooltip: {
          trigger: "axis" as const,
          backgroundColor: tokens.surfaceRaised,
          borderColor: tokens.rule,
          textStyle: { color: tokens.ink, fontSize: 12 },
          formatter: (points: unknown) => {
            const y = years[(points as { dataIndex: number }[])[0]?.dataIndex ?? 0];
            return [
              kind === "financial" ? `FY ${y.label}` : y.label,
              `Net worth ${y.net_worth === null ? "—" : short(Number(y.net_worth))}`,
              ...(y.added === null ? [] : [`Added ${signed(Number(y.added))}`]),
              ...(Number(y.first_counted) === 0 ? [] : [`First counted ${short(Number(y.first_counted))}`]),
            ].join("<br/>");
          },
        },
        grid: { left: 62, right: 12, top: 40, bottom: 24 },
        xAxis: {
          type: "category" as const,
          data: years.map((y) => y.label),
          axisLine: { onZero: false, lineStyle: { color: tokens.rule } },
          axisTick: { show: false },
          axisLabel: { color: lastInInk(tokens, years.length), fontSize: 11, hideOverlap: true },
        },
        yAxis: {
          type: "value" as const,
          splitNumber: 3,
          axisLabel: { color: tokens.inkMuted, fontSize: 10, formatter: (v: number) => fmtCompact(v, privacy, currency) },
          splitLine: { lineStyle: { color: tokens.rule, type: "dashed" as const } },
        },
        series: [
          piece("Before", tokens.main, (y) => y.bar.before),
          piece("First counted", tokens.inkMuted, (y) => y.bar.firstCounted, true),
          piece("Added", tokens.gain, (y) => y.bar.added),
          {
            // Only an outline: this money is gone.
            ...piece("Lost", "transparent", () => 0),
            data: years.map((y) => ({
              value: fromRupees(y.bar.lost, view),
              itemStyle: { borderColor: tokens.loss, borderType: "dashed" as const, borderWidth: y.bar.lost > 0 ? 1 : 0 },
            })),
            label: {
              show: labelled,
              position: "top" as const,
              color: tokens.ink,
              fontSize: 10,
              lineHeight: 13,
              align: "center" as const,
              formatter: ({ dataIndex }: { dataIndex: number }) => {
                const y = years[dataIndex];
                if (y.net_worth === null) return "—";
                return `${short(Number(y.net_worth))}${y.added === null ? "" : `\n{${Number(y.added) < 0 ? "loss" : "gain"}|${signed(Number(y.added))}}`}`;
              },
              rich: { gain: { color: tokens.gain, fontSize: 10 }, loss: { color: tokens.loss, fontSize: 10 } },
            },
            labelLayout: { hideOverlap: true },
          },
        ],
      };
    },
    [years, privacy, view, labelled, kind]
  );
  if (failed) {
    return (
      <div className="min-w-0 space-y-2">
        {control}
        <LoadError title={`${NAME} couldn't be loaded`} message={failed} onRetry={retry} />
      </div>
    );
  }
  const symbol = rupeeSymbol(view);
  const cell = (value: string | null) => (value === null ? "—" : tableRupees(value, privacy, view));
  return (
    <div className="min-w-0">
      <LedgerChart
        title={NAME}
        subtitle={`On 31 ${kind === "calendar" ? "December" : "March"}, and what each year added${pastAmountsNote(view)}`}
        ariaSummary="Bar chart of net worth at the end of each year and how much the year added."
        height={264}
        headingLevel={2}
        themeKey={`${themeKey}-years-${privacy}-${rupeesShownIn(view)}-${span}-${labelled}-${kind}`}
        buildOption={option}
        headerExtra={
          <>
            {control}
            <SegmentedControl label="Kind of year" size="sm" value={kind} onValueChange={setKind} items={[...KINDS]} />
            {(data?.years.length ?? 0) > FEW_YEARS && (
              <SegmentedControl label="Years shown" size="sm" value={span} onValueChange={setSpan} items={[...SPANS]} />
            )}
          </>
        }
        emptyMessage={data ? "No year to show yet." : "Loading…"}
        tableHeaders={["Year", `Net worth (${symbol})`, `Added (${symbol})`, ...(joined ? [`First counted (${symbol})`] : [])]}
        tableRows={years.map((y) => [y.label, cell(y.net_worth), cell(y.added), ...(joined ? [cell(y.first_counted)] : [])])}
      />
      {joined && (
        <p role="note" className="mt-1.5 text-sm text-ink-muted">
          Grey: money you already had, in accounts whose statements begin that year. It isn&apos;t counted as added.
        </p>
      )}
    </div>
  );
};
