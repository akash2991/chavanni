import type { ChartTokens } from "../../charts/theme";
import { fmtCompact } from "./compact";
import { type CurrencyView, OWN_CURRENCIES, rupeesShownIn } from "./currency";

// Parts shared by bar charts of money. The numbers drawn are already in the currency `view` shows rupees in.

/** What pressing or hovering a bar shows. */
export const barTooltip = (tokens: ChartTokens, privacy: boolean, view: CurrencyView = OWN_CURRENCIES) => ({
  tooltip: {
    trigger: "axis" as const,
    axisPointer: { type: "shadow" as const },
    backgroundColor: tokens.surfaceRaised,
    borderColor: tokens.rule,
    textStyle: { color: tokens.ink, fontSize: 12 },
    valueFormatter: (v: unknown) => (typeof v === "number" ? fmtCompact(v, privacy, rupeesShownIn(view)) : "—"),
  },
});
export const amountAxis = (tokens: ChartTokens, privacy: boolean, view: CurrencyView = OWN_CURRENCIES) => ({
  type: "value" as const,
  splitNumber: 3,
  axisLabel: { color: tokens.inkMuted, fontSize: 10, formatter: (v: number) => fmtCompact(v, privacy, rupeesShownIn(view)) },
  splitLine: { lineStyle: { color: tokens.rule, type: "dashed" as const } },
});
export const nameAxis = (tokens: ChartTokens, data: string[]) => ({
  type: "category" as const,
  data,
  axisLine: { lineStyle: { color: tokens.rule } },
  axisTick: { show: false },
  axisLabel: { color: tokens.inkMuted, fontSize: 11 },
});
