import React, { useMemo } from "react";
import type { components } from "../../api/schema";
import { dateAxis } from "../../charts/dateAxis";
import { LedgerChart } from "../../charts/LedgerChart";

type HoldingDetailResponse = components["schemas"]["HoldingDetailResponse"];

export const HoldingDetailPriceChart: React.FC<{
  detail: HoldingDetailResponse;
  privacy: boolean;
  themeKey: string;
}> = ({ detail, privacy, themeKey }) => {
  const detailPriceOption = useMemo(() => {
    const hist = detail?.price_history || [];
    return (tokens: ReturnType<typeof import("../../charts/theme").readChartTokens>) => {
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
          ...(privacy ? { valueFormatter: () => "₹ •••••" } : {}),
        },
        grid: { left: 48, right: 12, top: 12, bottom: 24 },
        xAxis: dateAxis(tokens, 10),
        yAxis: {
          type: "value" as const,
          scale: true,
          axisLabel: {
            color: tokens.inkMuted,
            fontSize: 10,
            ...(privacy ? { formatter: () => "₹••••" } : {}),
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
            data: hist.map((p) => [p.as_of, Number(p.price)]),
          },
        ],
      };
    };
  }, [detail, privacy]);

  if (detail.price_history.length <= 1) return null;
  const firstDay = detail.price_history[0].as_of;
  const adjusted = detail.corporate_actions.some(
    (ca) => ["SPLIT", "BONUS"].includes(ca.action_kind) && ca.ex_date > firstDay,
  );
  return (
            <LedgerChart
              title="Price / NAV history"
              subtitle={adjusted ? "Adjusted for splits and bonuses" : undefined}
              ariaSummary="Historical price chart"
              height={170}
              themeKey={`${themeKey}-${privacy}`}
              buildOption={detailPriceOption}
              tableHeaders={["Date", "Price (₹)", "Source"]}
              tableRows={detail.price_history
                .slice(-20)
                .reverse()
                .map((p) => [p.as_of, privacy ? "₹ •••••" : p.price, p.source])}
            />
  );
};
