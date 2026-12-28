import React, { useMemo } from "react";
import type { components } from "../../../../api/schema";
import { dateAxis } from "../../../../charts/dateAxis";
import { LedgerChart } from "../../../../charts/LedgerChart";
import { currencySymbol } from "../../../../lib/manualEntry";
import { fromRupees, pastAmountsNote, rupeeSymbol, tableRupees, useCurrency } from "../../../lib/currency";

type HoldingDetailResponse = components["schemas"]["HoldingDetailResponse"];

export const HoldingDetailPriceChart: React.FC<{
  detail: HoldingDetailResponse;
  privacy: boolean;
  themeKey: string;
}> = ({ detail, privacy, themeKey }) => {
  const view = useCurrency();
  const currency = (detail.holding.currency || "INR").toUpperCase();
  // A foreign holding's own prices, unless everything is switched to rupees.
  const ownPrices =
    currency !== "INR" &&
    view.choice !== "INR" &&
    detail.price_history.every((p) => p.native_price != null);
  const symbol = ownPrices ? currencySymbol(currency) : rupeeSymbol(view);
  const detailPriceOption = useMemo(() => {
    const hist = detail?.price_history || [];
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
            showSymbol: false,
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
  }, [detail, privacy, ownPrices, symbol, view]);

  if (detail.price_history.length <= 1) return null;
  const firstDay = detail.price_history[0].as_of;
  const adjusted = detail.corporate_actions.some(
    (ca) => ["SPLIT", "BONUS"].includes(ca.action_kind) && ca.ex_date > firstDay,
  );
  return (
            <LedgerChart
              title="Price / NAV history"
              subtitle={`In ${symbol}${ownPrices ? "" : pastAmountsNote(view)}${adjusted ? " · Adjusted for splits and bonuses" : ""}`}
              ariaSummary="Historical price chart"
              height={170}
              themeKey={`${themeKey}-${privacy}`}
              buildOption={detailPriceOption}
              tableHeaders={["Date", `Price (${symbol})`, "Source"]}
              tableRows={detail.price_history
                .slice(-20)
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
