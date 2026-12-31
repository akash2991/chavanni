import type { EChartsOption } from "echarts";
import React, { useMemo, useState } from "react";
import { LedgerChart } from "../../../charts/LedgerChart";
import type { ChartTokens } from "../../../charts/theme";
import { SegmentedControl } from "../../../components/ui";
import { distinctColours } from "../../lib/chartColours";
import { fmtCompactInr } from "../../lib/compact";
import { OWN_CURRENCIES, tableRupees } from "../../lib/currency";
import { amountAxis, barTooltip, nameAxis } from "../../lib/moneyBars";
import { monthLabel } from "../bank/bankShared";
import { shortMonth } from "../bank/bankText";
import { cardKey, type Cards } from "./cardText";

const TOTAL = "Total";

/** Bills paid in each month, by card or by who paid. A month without a statement has no bar and says —. */
export const CardMonths: React.FC<{ data: Cards; themeKey: string; privacy: boolean }> = ({ data, themeKey, privacy }) => {
  const [by, setBy] = useState<"card" | "person">("card");
  const { months, cards, payers } = data;
  const many = payers.length > 1;
  const shown = many ? by : "card";
  const parts = useMemo(() => {
    const all =
      shown === "card"
        ? cards.map((c) => ({ name: cardKey(c, cards, privacy), of: (m: Cards["months"][number]) => m.by_card[c.id] }))
        : payers.map((p) => ({ name: p.owner_label, of: (m: Cards["months"][number]) => m.by_payer[p.owner_id] }));
    // A card not paid in these dates needs no colour.
    return all.filter((part) => months.some((m) => part.of(m) !== undefined));
  }, [shown, cards, payers, months, privacy]);
  const option = useMemo(
    () => (tokens: ChartTokens): EChartsOption => {
      const colours = distinctColours(tokens, parts.length);
      return {
        ...barTooltip(tokens, privacy),
        legend: {
          bottom: 0, itemWidth: 10, itemHeight: 10, textStyle: { color: tokens.inkMuted, fontSize: 11 },
          data: parts.map((p) => p.name),
        },
        grid: { left: 8, right: 8, top: 24, bottom: 52, containLabel: true },
        xAxis: nameAxis(
          tokens,
          months.map((m, i) => {
            const name = m.total === null ? `${shortMonth(m.month)} —` : shortMonth(m.month);
            return i === 0 || m.month.endsWith("-01") ? `${name}\n${m.month.slice(0, 4)}` : name;
          })
        ),
        yAxis: amountAxis(tokens, privacy),
        series: [
          ...parts.map((part, i) => ({
            name: part.name,
            type: "bar" as const,
            stack: "paid",
            barMaxWidth: 34,
            itemStyle: { color: colours[i], borderColor: tokens.surfaceRaised, borderWidth: 1 },
            data: months.map((m) => (m.total === null ? null : Number(part.of(m) ?? 0))),
          })),
          {
            // Only its labels show, above each bar.
            name: TOTAL,
            type: "line",
            symbolSize: 1,
            lineStyle: { color: "transparent" },
            itemStyle: { color: "transparent" },
            label: {
              show: true, position: "top", color: tokens.ink, fontSize: 10, minMargin: 10,
              textBorderColor: tokens.surfaceRaised, textBorderWidth: 3,
              formatter: ({ value }) => (typeof value === "number" && value > 0 ? fmtCompactInr(value, privacy) : ""),
            },
            labelLayout: { hideOverlap: true },
            data: months.map((m) => (m.total === null ? null : Number(m.total))),
          },
        ],
      };
    },
    [parts, months, privacy]
  );
  return (
    <LedgerChart
      title="Bills paid each month"
      ariaSummary={`Stacked bar chart of the card bills paid in each month, by ${shown === "card" ? "card" : "who paid"}.`}
      height={280}
      headingLevel={2}
      themeKey={`${themeKey}-cards-${shown}-${privacy}`}
      buildOption={option}
      headerExtra={
        many && (
          <SegmentedControl
            label="Bills split by"
            size="sm"
            value={by}
            onValueChange={setBy}
            items={[{ value: "card", label: "Card" }, { value: "person", label: "Person" }]}
          />
        )
      }
      tableHeaders={["Month", "Paid (₹)", ...parts.map((p) => p.name)]}
      tableRows={months.map((m) => [
        monthLabel(m.month),
        m.total === null ? "—" : tableRupees(m.total, privacy, OWN_CURRENCIES),
        ...parts.map((p) => (m.total === null ? "—" : tableRupees(p.of(m) ?? "0", privacy, OWN_CURRENCIES))),
      ])}
    />
  );
};
