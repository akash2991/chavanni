import type { ECharts, EChartsOption } from "echarts";
import React, { useMemo, useRef } from "react";
import { loadECharts } from "../../charts/echartsLoader";
import { LedgerChart } from "../../charts/LedgerChart";
import type { ChartTokens } from "../../charts/theme";
import { useMediaQuery } from "../../hooks/useMediaQuery";
import { useTheme } from "../../theme/store";
import { distinctColours } from "../lib/chartColours";
import { fmtCompact, fmtCompactInr } from "../lib/compact";
import { rupeeText, showsNative, useCurrency, type CurrencyView } from "../lib/currency";
import { holdingName } from "../lib/holdingName";
import type { Holding, Row } from "./holdingFigures";

/** More bars than this can't be named, so the smallest share the last one. */
const MOST = 25;
const REST = "All others";

interface Part {
  /** Null for the smallest ones together. */
  id: number | null;
  name: string;
  /** For a phone. */
  short: string;
  pct: number;
  value: string;
}

/** Without the words every company's name ends in. */
const plainName = (h: Holding) =>
  holdingName(h).replace(/[\s,]+(Ltd|Limited|Inc|Incorporated|Corp|Corporation|PLC)\.?$/i, "");

function amount(h: Holding, privacy: boolean, view: CurrencyView, exact: boolean): string {
  const own = showsNative(h.currency, view) && (h.currency ?? "").toUpperCase() === "USD" ? h.native_market_value : null;
  if (own) {
    if (!exact || privacy) return fmtCompact(Number(own), privacy, "USD");
    return `$${Number(own).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  }
  return exact ? rupeeText(h.market_value!, privacy, view) : fmtCompactInr(Number(h.market_value), privacy, view);
}

/** Built as nodes, as a holding's name can come from a file. */
function tip(name: string, detail: string): HTMLElement {
  const box = document.createElement("div");
  const title = document.createElement("strong");
  title.textContent = name;
  const text = document.createElement("div");
  text.textContent = detail;
  box.append(title, text);
  return box;
}

const common = (tokens: ChartTokens, parts: Part[]) => ({
  tooltip: {
    trigger: "item" as const,
    confine: true,
    backgroundColor: tokens.surfaceRaised,
    borderColor: tokens.rule,
    textStyle: { color: tokens.ink, fontSize: 12 },
    formatter: (point: unknown) => {
      const part = parts[(point as { dataIndex: number }).dataIndex];
      return part ? tip(part.name, `${part.pct.toFixed(2)}% · ${part.value}`) : "";
    },
  },
});

function pieOption(tokens: ChartTokens, parts: Part[], colours: string[]): EChartsOption {
  const series = (narrow: boolean) => ({
    type: "pie" as const,
    radius: narrow ? "60%" : "68%",
    minShowLabelAngle: narrow ? 14.4 : 6,
    avoidLabelOverlap: true,
    label: {
      width: narrow ? 60 : 120,
      overflow: "truncate" as const,
      color: tokens.ink,
      fontSize: narrow ? 10 : 11,
      lineHeight: narrow ? 13 : 15,
      formatter: ({ dataIndex }: { dataIndex: number }) => {
        const part = parts[dataIndex];
        return `${narrow ? part.short : part.name}\n${part.pct.toFixed(1)}%`;
      },
    },
    labelLine: { length: narrow ? 6 : 14, length2: narrow ? 6 : 12, lineStyle: { color: tokens.inkMuted } },
    itemStyle: { borderColor: tokens.surfaceRaised, borderWidth: 1 },
    data: parts.map((p, i) => ({ name: p.name, value: p.pct, itemStyle: { color: colours[i] } })),
  });
  return {
    ...common(tokens, parts),
    series: [series(false)],
    media: [
      { query: { maxWidth: 480 }, option: { series: [series(true)] } },
      { option: { series: [series(false)] } },
    ],
  };
}

function barOption(tokens: ChartTokens, parts: Part[], colours: string[]): EChartsOption {
  const names = (narrow: boolean) => ({
    interval: 0,
    rotate: narrow ? 60 : 45,
    width: narrow ? 64 : 96,
    overflow: "truncate" as const,
    color: tokens.inkMuted,
    fontSize: narrow ? 9 : 11,
    formatter: (at: string) => parts[Number(at)]?.[narrow ? "short" : "name"] ?? "",
  });
  return {
    ...common(tokens, parts),
    grid: { left: 8, right: 8, top: 12, bottom: 8, containLabel: true },
    xAxis: {
      type: "category",
      // Two holdings can have one name.
      data: parts.map((_, i) => String(i)),
      axisLine: { lineStyle: { color: tokens.rule } },
      axisTick: { show: false },
      axisLabel: names(false),
    },
    yAxis: {
      type: "value",
      splitNumber: 4,
      axisLabel: { color: tokens.inkMuted, fontSize: 10, formatter: "{value}%" },
      splitLine: { lineStyle: { color: tokens.rule, type: "dashed" } },
    },
    series: [
      {
        type: "bar",
        barMaxWidth: 44,
        data: parts.map((p, i) => ({ value: p.pct, itemStyle: { color: colours[i], borderRadius: [3, 3, 0, 0] } })),
      },
    ],
    media: [
      { query: { maxWidth: 480 }, option: { xAxis: { axisLabel: names(true) } } },
      { option: { xAxis: { axisLabel: names(false) } } },
    ],
  };
}

/** How much of the tab each stock is, as a pie and as bars. A holding of several people is one. */
const StockShares: React.FC<{
  /** The tab's name. */
  of: string;
  rows: Row[];
  privacy: boolean;
  onSelect: (instrumentId: number) => void;
}> = ({ of, rows, privacy, onSelect }) => {
  const { key: themeKey } = useTheme();
  const view = useCurrency();
  const phone = useMediaQuery("(max-width: 480px)");
  const { all, parts, noValue } = useMemo(() => {
    const valued = rows.filter((r) => Number(r.sharePct ?? 0) > 0);
    const all = valued
      .map(({ holding: h, sharePct }): Part & { exact: string } => ({
        id: h.instrument_id,
        name: plainName(h),
        short: h.ticker?.replace(/\.(NS|BO)$/, "") || plainName(h),
        pct: Number(sharePct),
        value: amount(h, privacy, view, false),
        exact: amount(h, privacy, view, true),
      }))
      .sort((a, b) => b.pct - a.pct);
    const rest = all.length > MOST ? all.slice(MOST - 1) : [];
    const parts: Part[] = rest.length
      ? [
          ...all.slice(0, MOST - 1),
          { id: null, name: REST, short: "Others", pct: rest.reduce((sum, p) => sum + p.pct, 0), value: `${rest.length} stocks` },
        ]
      : all;
    return { all, parts, noValue: rows.filter((r) => r.holding.market_value === null).length };
  }, [rows, privacy, view]);
  const build = useMemo(() => {
    const drawn = (option: typeof pieOption) => (tokens: ChartTokens) =>
      option(tokens, parts, distinctColours(tokens, parts.length));
    return { pie: drawn(pieOption), bars: drawn(barOption) };
  }, [parts]);

  const now = useRef({ parts, onSelect });
  now.current = { parts, onSelect };
  const ready = useRef(new WeakSet<ECharts>());
  // Upstream's chart card has no click of its own, so the chart gets one just before the first press lands.
  const listen = async (event: React.PointerEvent) => {
    const drawing = (event.target as Element).closest<HTMLElement>("[role=img]");
    const chart = drawing && (await loadECharts()).getInstanceByDom(drawing);
    if (!chart || ready.current.has(chart)) return;
    ready.current.add(chart);
    let told: number | null = null;
    chart.on("click", ({ dataIndex }) => {
      const id = now.current.parts[dataIndex]?.id ?? null;
      // A finger can't hover: the first tap says what it is, and the second opens it.
      const tells = window.matchMedia("(hover: none)").matches && told !== dataIndex;
      told = dataIndex;
      if (id !== null && !tells) now.current.onSelect(id);
    });
  };

  if (all.length < 2) return null;
  const shared = {
    headingLevel: 2 as const,
    themeKey: `${themeKey}-${privacy}-${view.choice}`,
    tableHeaders: ["Stock", "Share", "Value"],
    tableRows: all.map((p) => [p.name, `${p.pct.toFixed(2)}%`, p.exact]),
  };
  return (
    <section aria-label={`Allocation of ${of}`} className="space-y-1.5">
      <div className="grid grid-cols-1 gap-3 xl:grid-cols-2" onPointerDown={(e) => void listen(e)}>
        <LedgerChart
          {...shared}
          height={phone ? 300 : 380}
          title="Allocation by stock"
          subtitle={`Share of the value of ${of}`}
          ariaSummary={`Pie chart of each stock's share of ${of}. The largest is ${all[0].name}, ${all[0].pct.toFixed(1)}%. Show as table lists them all.`}
          buildOption={build.pie}
        />
        <LedgerChart
          {...shared}
          height={380}
          title="Allocation, largest first"
          subtitle={`Share of the value of ${of}`}
          ariaSummary={`Bar chart of each stock's share of ${of}, largest first. Show as table lists them all.`}
          buildOption={build.bars}
        />
      </div>
      {noValue > 0 && (
        <p role="note" className="text-sm text-ink-muted">
          {noValue === 1 ? "1 holding without a price is" : `${noValue} holdings without a price are`} left out.
        </p>
      )}
    </section>
  );
};
export default StockShares;
