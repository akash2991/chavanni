import type { ChartTokens } from "../../charts/theme";
import { fmtCompactInr } from "./compact";

// Parts shared by bar charts of rupees.

/** What pressing or hovering a bar shows. */
export const barTooltip = (tokens: ChartTokens, privacy: boolean) => ({
  tooltip: {
    trigger: "axis" as const,
    axisPointer: { type: "shadow" as const },
    backgroundColor: tokens.surfaceRaised,
    borderColor: tokens.rule,
    textStyle: { color: tokens.ink, fontSize: 12 },
    valueFormatter: (v: unknown) => (typeof v === "number" ? fmtCompactInr(v, privacy) : "—"),
  },
});
export const amountAxis = (tokens: ChartTokens, privacy: boolean) => ({
  type: "value" as const,
  splitNumber: 3,
  axisLabel: { color: tokens.inkMuted, fontSize: 10, formatter: (v: number) => fmtCompactInr(v, privacy) },
  splitLine: { lineStyle: { color: tokens.rule, type: "dashed" as const } },
});
export const nameAxis = (tokens: ChartTokens, data: string[]) => ({
  type: "category" as const,
  data,
  axisLine: { lineStyle: { color: tokens.rule } },
  axisTick: { show: false },
  axisLabel: { color: tokens.inkMuted, fontSize: 11 },
});
