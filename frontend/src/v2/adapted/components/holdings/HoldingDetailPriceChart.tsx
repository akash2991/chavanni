import React, { useMemo } from "react";
import type { components } from "../../../../api/schema";
import { dateAxis } from "../../../../charts/dateAxis";
import { LedgerChart } from "../../../../charts/LedgerChart";
import { currencySymbol } from "../../../../lib/manualEntry";
import { LoadError } from "../../../components/LoadError";
import { PanelRange, rangeText } from "../../../components/PanelRange";
import { useRangedReport } from "../../../hooks/useRangedReport";
import { fromRupees, pastAmountsNote, rupeeSymbol, tableRupees, useCurrency } from "../../../lib/currency";

type PriceHistoryResponse = components["schemas"]["PriceHistoryResponse"];
type HoldingDetailResponse = components["schemas"]["HoldingDetailResponse"];

/** Beside the range buttons, a sign would read as "₹1M". */
const inWords = (symbol: string) => ({ "₹": "rupees", $: "dollars" })[symbol] ?? symbol;

export const HoldingDetailPriceChart: React.FC<{
  detail: HoldingDetailResponse;
  privacy: boolean;
  themeKey: string;
}> = ({ detail, privacy, themeKey }) => {
  const view = useCurrency();
  const report = useRangedReport<PriceHistoryResponse>(
    "price",
    detail.price_history.length > 1 ? `/api/price-history/${detail.holding.instrument_id}` : null,
    detail
  );
  const history = useMemo(() => report.data?.prices ?? [], [report.data]);
  const currency = (detail.holding.currency || "INR").toUpperCase();
  // A foreign holding's own prices, unless everything is switched to rupees.
  const ownPrices =
    currency !== "INR" &&
    view.choice !== "INR" &&
    history.every((p) => p.native_price != null);
  const symbol = ownPrices ? currencySymbol(currency) : rupeeSymbol(view);
  const detailPriceOption = useMemo(() => {
    const hist = history;
    return (tokens: ReturnType<typeof import("../../../../charts/theme").readChartTokens>) => {
      const areaGrad = {
        type: "linear" as const,
        x: 0,
        y: 0,
        x2: 0,
        y2: 1,
        colorStops: [
          { offset: 0, color: tokens.areaFrom },
          { offset: 1, color: tokens.areaTo },
        ],
      };
      return {
        tooltip: {
          trigger: "axis" as const,
          backgroundColor: tokens.surfaceRaised,
          borderColor: tokens.rule,
          textStyle: { color: tokens.ink, fontSize: 12 },
          ...(privacy ? { valueFormatter: () => `${symbol} •••••` } : {}),
        },
        grid: { left: 48, right: 12, top: 12, bottom: 24 },
        xAxis: dateAxis(tokens, 10),
        yAxis: {
          type: "value" as const,
          scale: true,
          axisLabel: {
            color: tokens.inkMuted,
            fontSize: 10,
            ...(privacy ? { formatter: () => `${symbol}••••` } : {}),
          },
          splitLine: { lineStyle: { color: tokens.rule, type: "dashed" as const } },
        },
        series: [
          {
            name: "Price / NAV",
            type: "line" as const,
            // One price alone has no line to show.
            showSymbol: hist.length === 1,
            lineStyle: { color: tokens.main, width: 2 },
            areaStyle: { color: areaGrad },
            data: hist.map((p) => [
              p.as_of,
              ownPrices
                ? Number(p.native_price)
                : Number(fromRupees(Number(p.price), view).toFixed(2)),
            ]),
          },
        ],
      };
    };
  }, [history, privacy, ownPrices, symbol, view]);

  if (detail.price_history.length <= 1) return null;
  if (report.failed) {
    return <LoadError title="Prices couldn't be loaded" message={report.failed} onRetry={report.retry} />;
  }
  const firstDay = history[0]?.as_of ?? "";
  const adjusted = detail.corporate_actions.some(
    (ca) => ["SPLIT", "BONUS"].includes(ca.action_kind) && firstDay && ca.ex_date > firstDay,
  );
  return (
            <LedgerChart
              title="Price / NAV history"
              subtitle={`${report.data ? `${rangeText(report.data.range)} · ` : ""}In ${inWords(symbol)}${ownPrices ? "" : pastAmountsNote(view)}${adjusted ? " · Adjusted for splits and bonuses" : ""}`}
              ariaSummary="Historical price chart"
              height={170}
              themeKey={`${themeKey}-${privacy}`}
              headerExtra={<PanelRange of="Price / NAV history" range={report} />}
              emptyMessage={report.data ? "No price in this period." : "Loading…"}
              buildOption={detailPriceOption}
              tableHeaders={["Date", `Price (${symbol})`, "Source"]}
              tableRows={[...history]
                .reverse()
                .map((p) => [
                  p.as_of,
                  privacy
                    ? `${symbol} •••••`
                    : ownPrices
                      ? p.native_price!
                      : rupeeSymbol(view) === "₹"
                        ? p.price
                        : tableRupees(p.price, privacy, view),
                  p.source,
                ])}
            />
  );
};
