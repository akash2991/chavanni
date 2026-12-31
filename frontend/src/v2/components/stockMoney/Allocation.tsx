import React, { useMemo } from "react";
import { useRemembered } from "../../hooks/useRemembered";
import { fmtCompact, fmtCompactInr } from "../../lib/compact";
import { showsNative, useCurrency } from "../../lib/currency";
import { holdingName } from "../../lib/holdingName";
import type { Row } from "../holdingFigures";
import { Drawing } from "./Drawing";
import { bars, largest, MOST, pie, plainName, type Part } from "./drawings";
import { Choice, PIE_OR_BARS, ViewCard } from "./StockView";

/** Holdings in the order of the chart: those with a share of the tab, largest first. */
export const byShare = (rows: Row[]): Row[] =>
  rows.filter((r) => Number(r.sharePct ?? 0) > 0).sort((a, b) => Number(b.sharePct) - Number(a.sharePct));

/** How much of a stock tab each stock is. A holding of several people is one. */
const Allocation: React.FC<{
  /** The tab's name. */
  of: string;
  /** From `byShare`. */
  rows: Row[];
  colours: string[];
  privacy: boolean;
  onSelect: (instrumentId: number) => void;
}> = ({ of, rows, colours, privacy, onSelect }) => {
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
  if (rows.length < 2) return null;
  return (
    <ViewCard
      name={of}
      choices={<Choice label="Draw the allocation as" value={drawn} onChange={setDrawn} items={PIE_OR_BARS} />}
    >
        <Drawing
          build={build}
          onPick={(at) => {
            const row = largestAt(rows, at);
            if (row) onSelect(row.holding.instrument_id);
          }}
          summary={`${drawn === "pie" ? "Pie" : "Bar"} chart of each stock's share of ${of}, largest first. The table below lists them all.`}
        />
    </ViewCard>
  );
};

/** The holding a part stands for; none for the smallest ones together. */
const largestAt = (rows: Row[], at: number): Row | null => (rows.length > MOST && at === MOST - 1 ? null : rows[at]);

export default Allocation;
