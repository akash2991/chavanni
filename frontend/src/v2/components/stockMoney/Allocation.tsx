import React, { useMemo } from "react";
import type { components } from "../../../api/schema";
import { Money, ReturnBadge } from "../../../components/money/Money";
import { useRemembered } from "../../hooks/useRemembered";
import { fmtCompact, fmtCompactInr } from "../../lib/compact";
import { showsNative, useCurrency } from "../../lib/currency";
import { holdingName } from "../../lib/holdingName";
import type { rowTotals, Row, Xirr } from "../holdingFigures";
import { moneyIn } from "../HoldingsCards";
import { OneMark } from "../OneMark";
import { Drawing } from "./Drawing";
import { bars, largest, MOST, pie, plainName, type Part } from "./drawings";
import { Choice, PIE_OR_BARS, several, ViewCard } from "./StockView";

/** Holdings in the order of the chart: those with a share of the tab, largest first. */
export const byShare = (rows: Row[]): Row[] =>
  rows.filter((r) => Number(r.sharePct ?? 0) > 0).sort((a, b) => Number(b.sharePct) - Number(a.sharePct));

/** What a stock tab is worth, and how much of it each stock is. A holding of several people is one. */
const Allocation: React.FC<{
  /** The tab's name. */
  of: string;
  count: number;
  /** From `byShare`. */
  rows: Row[];
  colours: string[];
  totals: ReturnType<typeof rowTotals>;
  xirr: Xirr | null;
  summary: components["schemas"]["HoldingsSummaryResponse"] | null;
  /** The exchange rate behind the figures. */
  rate: string | null;
  privacy: boolean;
  onSelect: (instrumentId: number) => void;
}> = ({ of, count, rows, colours, totals, xirr, summary, rate, privacy, onSelect }) => {
  const view = useCurrency();
  const [drawn, setDrawn] = useRemembered<"pie" | "bars">("allocation_chart", ["pie", "bars"], "pie");
  const build = useMemo(() => {
    const parts = rows.map(({ holding: h, sharePct }): Part => {
      const name = plainName(holdingName(h));
      const own = showsNative(h.currency, view) && (h.currency ?? "").toUpperCase() === "USD" ? h.native_market_value : null;
      return {
        name,
        short: h.ticker?.replace(/\.(NS|BO)$/, "") || name,
        pct: Number(sharePct),
        value: own ? fmtCompact(Number(own), privacy, "USD") : fmtCompactInr(Number(h.market_value), privacy, view),
      };
    });
    return (drawn === "pie" ? pie : bars)(largest(parts), colours);
  }, [rows, colours, drawn, privacy, view]);
  const money = moneyIn(totals, privacy);
  const marked = [
    { of: "value", quality: summary?.market_value_quality },
    { of: "gain", quality: summary?.gain_quality },
    { of: "invested", quality: summary?.invested_quality },
  ];
  // One mark for both: what makes the figures uncertain, and what they mean.
  const notes = [
    { label: "Value and gain", note: "Value is at the latest price, and the chart is each stock's share of it. Gain is on what you still hold." },
    { label: "XIRR", note: `The yearly return on your money, sold holdings included.${xirr && xirr.left_out_count > 0 ? ` It leaves out ${several(xirr.left_out_count, "holding")}.` : ""}` },
    rate && { label: "Exchange rate", note: rate },
  ];
  return (
    <ViewCard
      name={of}
      top={{
        name: `Value of ${several(count, "holding")}`,
        value: <Money value={totals.netWorth} {...money} />,
        mark: <OneMark subject={of} figures={marked} notes={notes} privacy={privacy} />,
        facts: [
          {
            name: "Gain, not sold yet",
            value: <Money value={totals.gain} pct={totals.gainPct} signed showArrow {...money} />,
            note: <>on <Money value={totals.invested} {...money} /> invested</>,
          },
          {
            name: "XIRR",
            value: xirr ? <ReturnBadge kind="XIRR" ratePct={xirr.pct} annualised={xirr.annualised} compact /> : "—",
            note: xirr?.multi_root_warning && <span className="text-warning">More than one answer fits</span>,
          },
        ],
      }}
      choices={rows.length > 1 && <Choice label="Draw the allocation as" value={drawn} onChange={setDrawn} items={PIE_OR_BARS} />}
    >
      {rows.length > 1 && (
        <Drawing
          build={build}
          onPick={(at) => {
            const row = largestAt(rows, at);
            if (row) onSelect(row.holding.instrument_id);
          }}
          summary={`${drawn === "pie" ? "Pie" : "Bar"} chart of each stock's share of ${of}, largest first. The table below lists them all.`}
        />
      )}
    </ViewCard>
  );
};

/** The holding a part stands for; none for the smallest ones together. */
const largestAt = (rows: Row[], at: number): Row | null => (rows.length > MOST && at === MOST - 1 ? null : rows[at]);

export default Allocation;
