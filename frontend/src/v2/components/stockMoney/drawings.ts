import type { EChartsOption } from "echarts";
import type { ChartTokens } from "../../../charts/theme";
import { fmtCompact } from "../../lib/compact";

type Shown = "INR" | "USD";

/** One slice or bar: how much of the whole it is. */
export interface Part {
  name: string;
  /** For a phone. */
  short: string;
  pct: number;
  value: string;
}

/** More bars than this can't be named, so the smallest share the last one. */
export const MOST = 25;

export function largest(parts: Part[]): Part[] {
  if (parts.length <= MOST) return parts;
  const rest = parts.slice(MOST - 1);
  const pct = rest.reduce((sum, p) => sum + p.pct, 0);
  return [...parts.slice(0, MOST - 1), { name: "All others", short: "Others", pct, value: `${rest.length} stocks` }];
}

/** Without the words every company's name ends in. */
export const plainName = (name: string) =>
  name.replace(/[\s,]+(Ltd|Limited|Inc|Incorporated|Corp|Corporation|PLC)\.?$/i, "");

/** So that a long name never hides the figure after it. */
const cut = (name: string, most: number) => (name.length > most ? `${name.slice(0, most - 1)}…` : name);

/** Built as nodes, as a name can come from a file. */
function tip(name: string, lines: string[]): HTMLElement {
  const box = document.createElement("div");
  const title = document.createElement("strong");
  title.textContent = name;
  box.append(title);
  for (const line of lines) {
    const text = document.createElement("div");
    text.textContent = line;
    box.append(text);
  }
  return box;
}

const tooltip = (tokens: ChartTokens) => ({
  confine: true,
  backgroundColor: tokens.surfaceRaised,
  borderColor: tokens.rule,
  textStyle: { color: tokens.ink, fontSize: 12 },
});

const partTip = (tokens: ChartTokens, parts: Part[]) => ({
  ...tooltip(tokens),
  trigger: "item" as const,
  formatter: (point: unknown) => {
    const part = parts[(point as { dataIndex: number }).dataIndex];
    return part ? tip(part.name, [`${part.pct.toFixed(2)}% · ${part.value}`]) : "";
  },
});

export const pie = (parts: Part[], colours: string[]) => (tokens: ChartTokens): EChartsOption => {
  const series = (narrow: boolean) => ({
    type: "pie" as const,
    radius: narrow ? "66%" : "80%",
    minShowLabelAngle: narrow ? 14.4 : 6,
    avoidLabelOverlap: true,
    label: {
      color: tokens.ink,
      fontSize: narrow ? 10 : 12,
      lineHeight: narrow ? 13 : 16,
      formatter: ({ dataIndex }: { dataIndex: number }) => {
        const part = parts[dataIndex];
        return narrow ? `${cut(part.short, 9)}\n${part.pct.toFixed(1)}%` : `${cut(part.name, 24)}  ${part.pct.toFixed(1)}%`;
      },
    },
    labelLine: { length: narrow ? 6 : 14, length2: narrow ? 6 : 12, lineStyle: { color: tokens.inkMuted } },
    itemStyle: { borderColor: tokens.surfaceRaised, borderWidth: 1 },
    data: parts.map((p, i) => ({ name: p.name, value: p.pct, itemStyle: { color: colours[i] } })),
  });
  return {
    tooltip: partTip(tokens, parts),
    series: [series(false)],
    media: [
      { query: { maxWidth: 480 }, option: { series: [series(true)] } },
      { option: { series: [series(false)] } },
    ],
  };
};

const axes = (tokens: ChartTokens, amount: (v: number) => string) => ({
  grid: { left: 8, right: 16, top: 24, bottom: 8, containLabel: true },
  yAxis: {
    type: "value" as const,
    splitNumber: 4,
    axisLabel: { color: tokens.inkMuted, fontSize: 11, formatter: amount },
    splitLine: { lineStyle: { color: tokens.rule, type: "dashed" as const } },
  },
});

const category = (tokens: ChartTokens, data: string[]) => ({
  type: "category" as const,
  data,
  axisLine: { lineStyle: { color: tokens.rule } },
  axisTick: { show: false },
});

export const bars = (parts: Part[], colours: string[]) => (tokens: ChartTokens): EChartsOption => {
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
    tooltip: partTip(tokens, parts),
    ...axes(tokens, (v) => `${v}%`),
    // Two holdings can have one name.
    xAxis: { ...category(tokens, parts.map((_, i) => String(i))), axisLabel: names(false) },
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
};

export interface Stack {
  name: string;
  values: Array<number | null>;
  colour: (tokens: ChartTokens) => string;
  /** 1 is the full colour. */
  strength?: number;
}

export interface Bar {
  label: string;
  /** The server's sum of the bar's parts. */
  total: number | null;
  /** More to say of it when it is pointed at. */
  more?: string[];
}

/** A bar for each group, with its total above it; more than one part makes it a stack with a legend. */
export const stacks = (groups: Bar[], parts: Stack[], { currency, privacy }: { currency: Shown; privacy: boolean }) =>
  (tokens: ChartTokens): EChartsOption => {
    const text = (v: number | null) => (v === null ? "—" : fmtCompact(v, privacy, currency));
    const base = axes(tokens, text);
    const several = parts.length > 1;
    // Many years are two lines of legend on a phone.
    const legendRoom = (narrow: boolean) => (!several ? 8 : narrow && parts.length > 4 ? 52 : 32);
    // A few names are all written, cut where they are too long; of many years, every second or third is enough.
    const few = groups.length <= 6;
    const names = (narrow: boolean) => ({
      color: tokens.inkMuted, fontSize: narrow ? 11 : 12, hideOverlap: !few,
      ...(few ? { interval: 0, width: narrow ? 270 / groups.length - 6 : 140, overflow: "truncate" as const } : {}),
    });
    return {
      tooltip: {
        ...tooltip(tokens),
        trigger: "axis",
        axisPointer: { type: "shadow" },
        formatter: (points: unknown) => {
          const at = (points as { dataIndex: number }[])[0]?.dataIndex;
          const group = groups[at];
          if (!group) return "";
          const own = several ? parts.filter((p) => p.values[at]).map((p) => `${p.name}: ${text(p.values[at])}`) : [];
          return tip(group.label, [text(group.total), ...own, ...(group.more ?? [])]);
        },
      },
      legend: {
        show: several,
        bottom: 0,
        itemWidth: 10,
        itemHeight: 10,
        data: parts.map((p) => p.name),
        textStyle: { color: tokens.inkMuted, fontSize: 12 },
      },
      ...base,
      grid: { ...base.grid, bottom: legendRoom(false) },
      xAxis: {
        ...category(tokens, groups.map((g) => g.label)),
        axisLabel: names(false),
      },
      series: [
        ...parts.map((p) => ({
          name: p.name,
          type: "bar" as const,
          stack: "all",
          barMaxWidth: 64,
          itemStyle: {
            color: p.colour(tokens), opacity: p.strength ?? 1, borderColor: tokens.surfaceRaised, borderWidth: several ? 1 : 0,
          },
          data: p.values.map((v) => v ?? "-"),
        })),
        // An empty part on top of each bar, only to write its total.
        {
          type: "bar" as const,
          stack: "all",
          silent: true,
          data: groups.map(() => 0),
          label: {
            show: groups.length <= 13,
            position: "top" as const,
            color: tokens.ink,
            fontSize: 12,
            formatter: ({ dataIndex }: { dataIndex: number }) => (groups[dataIndex].total ? text(groups[dataIndex].total) : ""),
          },
        },
      ],
      // Totals side by side on a phone run into each other.
      media: [
        { query: { maxWidth: 480 }, option: { grid: { bottom: legendRoom(true) }, xAxis: { axisLabel: names(true) }, series: [...parts.map(() => ({})), { label: { show: groups.length <= 5 } }] } },
        { option: { grid: { bottom: legendRoom(false) }, xAxis: { axisLabel: names(false) }, series: [...parts.map(() => ({})), { label: { show: groups.length <= 13 } }] } },
      ],
    };
  };
