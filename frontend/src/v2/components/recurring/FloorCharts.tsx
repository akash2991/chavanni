import type { EChartsOption } from "echarts";
import React, { useMemo, useState } from "react";
import { LedgerChart } from "../../../charts/LedgerChart";
import type { ChartTokens } from "../../../charts/theme";
import { Badge, SegmentedControl } from "../../../components/ui";
import { formatDayMonth } from "../../../lib/istDate";
import { OWN_CURRENCIES, tableRupees } from "../../lib/currency";
import { fmtCompactInr } from "../../lib/compact";
import { monthLabel, Rupees } from "../bank/bankShared";
import { payeeText, shortMonth } from "../bank/bankText";
import { costIn, GROUPS, groupLabel, type Recurring, type Unit, UNIT_TEXT } from "./recurringText";

const colour = (tokens: ChartTokens, group: string) => tokens.palette[GROUPS.findIndex((g) => g.value === group)];

const common = (tokens: ChartTokens, privacy: boolean) => ({
  tooltip: {
    trigger: "axis" as const,
    axisPointer: { type: "shadow" as const },
    backgroundColor: tokens.surfaceRaised,
    borderColor: tokens.rule,
    textStyle: { color: tokens.ink, fontSize: 12 },
    valueFormatter: (v: unknown) => (typeof v === "number" ? fmtCompactInr(v, privacy) : "—"),
  },
});
const amounts = (tokens: ChartTokens, privacy: boolean) => ({
  type: "value" as const,
  splitNumber: 3,
  axisLabel: { color: tokens.inkMuted, fontSize: 10, formatter: (v: number) => fmtCompactInr(v, privacy) },
  splitLine: { lineStyle: { color: tokens.rule, type: "dashed" as const } },
});
const names = (tokens: ChartTokens, data: string[]) => ({
  type: "category" as const,
  data,
  axisLine: { lineStyle: { color: tokens.rule } },
  axisTick: { show: false },
  axisLabel: { color: tokens.inkMuted, fontSize: 11 },
});

/** What a year or a month costs at least, by what it is for or by who pays. */
export const FloorSplit: React.FC<{ data: Recurring; unit: Unit; themeKey: string; privacy: boolean }> = ({
  data, unit, themeKey, privacy,
}) => {
  const [by, setBy] = useState<"group" | "person">("group");
  const many = data.people.length > 1;
  const shown = many ? by : "group";
  const rows = useMemo(
    () =>
      shown === "group"
        ? data.groups.map((g) => ({ label: groupLabel(g.group), group: g.group as string, cost: costIn(g, unit) }))
        : data.people.map((p) => ({ label: p.owner_label, group: "", cost: costIn(p, unit) })),
    [data, shown, unit]
  );
  const option = useMemo(
    () => (tokens: ChartTokens): EChartsOption => ({
      ...common(tokens, privacy),
      grid: { left: 8, right: 64, top: 8, bottom: 8, containLabel: true },
      xAxis: { ...amounts(tokens, privacy), axisLabel: { show: false }, splitLine: { show: false } },
      yAxis: { ...names(tokens, rows.map((r) => r.label)), inverse: true },
      series: [
        {
          name: unit === "year" ? "A year" : "A month",
          type: "bar",
          barMaxWidth: 22,
          data: rows.map((r) => ({
            value: Number(r.cost),
            itemStyle: { color: r.group ? colour(tokens, r.group) : tokens.main, borderRadius: [0, 4, 4, 0] },
          })),
          label: {
            show: true,
            position: "right",
            color: tokens.ink,
            fontSize: 11,
            formatter: ({ value }) => (typeof value === "number" ? fmtCompactInr(value, privacy) : "—"),
          },
        },
      ],
    }),
    [rows, unit, privacy]
  );
  return (
    <LedgerChart
      title="Where it goes"
      ariaSummary={`Bar chart of the minimum ${UNIT_TEXT[unit]} by ${shown === "group" ? "what it is for" : "who pays"}.`}
      height={248}
      headingLevel={2}
      themeKey={`${themeKey}-${shown}-${unit}-${privacy}`}
      buildOption={option}
      headerExtra={
        many && (
          <SegmentedControl
            label="Split by"
            size="sm"
            value={by}
            onValueChange={setBy}
            items={[{ value: "group", label: "Type" }, { value: "person", label: "Person" }]}
          />
        )
      }
      tableHeaders={[shown === "group" ? "Type" : "Person", `${unit === "year" ? "A year" : "A month"} (₹)`]}
      tableRows={rows.map((r) => [r.label, tableRupees(r.cost, privacy, OWN_CURRENCIES)])}
    />
  );
};

/** This month and the next eleven, with what isn't paid every month named below. */
export const DueMonths: React.FC<{ data: Recurring; themeKey: string; privacy: boolean }> = ({
  data, themeKey, privacy,
}) => {
  const { months, groups } = data;
  const option = useMemo(
    () => (tokens: ChartTokens): EChartsOption => ({
      ...common(tokens, privacy),
      legend: { bottom: 0, itemWidth: 10, itemHeight: 10, textStyle: { color: tokens.inkMuted, fontSize: 11 } },
      grid: { left: 8, right: 8, top: 12, bottom: 56, containLabel: true },
      xAxis: names(tokens, months.map((m) => shortMonth(m.month))),
      yAxis: amounts(tokens, privacy),
      series: groups.map(({ group }) => ({
        name: groupLabel(group),
        type: "bar" as const,
        stack: "due",
        barMaxWidth: 34,
        itemStyle: { color: colour(tokens, group), borderColor: tokens.surfaceRaised, borderWidth: 1 },
        data: months.map((m) => Number(m.by_group[group] ?? 0)),
      })),
    }),
    [months, groups, privacy]
  );
  const dues = months.flatMap((m) => m.dues);
  return (
    <div className="min-w-0 space-y-3">
      <LedgerChart
        title="What falls due when"
        ariaSummary="Stacked bar chart of what is due in each of the next twelve months, by type."
        height={280}
        headingLevel={2}
        themeKey={`${themeKey}-due-${privacy}`}
        buildOption={option}
        tableHeaders={["Month", "Due (₹)", ...groups.map((g) => groupLabel(g.group))]}
        tableRows={months.map((m) => [
          monthLabel(m.month),
          tableRupees(m.total, privacy, OWN_CURRENCIES),
          ...groups.map((g) => (m.by_group[g.group] ? tableRupees(m.by_group[g.group], privacy, OWN_CURRENCIES) : "—")),
        ])}
      />
      {dues.length > 0 && (
        <section className="space-y-1">
          <h3 className="text-base font-semibold tracking-tight">Not every month</h3>
          <ul className="flex gap-2 overflow-x-auto pb-2" tabIndex={0} aria-label="Payments that aren't due every month">
            {dues.map((d) => (
              <li key={`${d.id}-${d.day}`} className="w-40 shrink-0 space-y-0.5 rounded-box border border-rule bg-surface-raised p-2 text-sm">
                <div className="text-ink-muted">{formatDayMonth(d.day)}</div>
                <div className="truncate">{payeeText(d.name, privacy)}</div>
                <div className="font-semibold tabular-nums"><Rupees value={d.amount} privacy={privacy} whole /></div>
                <Badge>{groupLabel(d.group)}</Badge>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
};
