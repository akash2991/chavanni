import React, { useRef } from "react";
import type { components } from "../../api/schema";
import { Money, ReturnBadge } from "../../components/money/Money";
import { Button, SegmentedControl } from "../../components/ui";
import { X } from "../../components/ui/icons";
import { hasQualityBadge } from "../../lib/quality";
import { useCurrency } from "../lib/currency";
import { holdingName } from "../lib/holdingName";
import { Columns } from "./Columns";
import { columnColour, OTHERS, type FundChoice, type FundsBy } from "./fundParts";
import { ALL_FUNDS, rowTotals, type Holding, type Xirr } from "./holdingFigures";
import { moneyIn } from "./HoldingsCards";
import { OneMark } from "./OneMark";
import { Choice, Dot, several, ViewCard } from "./stockMoney/StockView";
import { useOldestDay } from "./UpdatedOn";

const NAMES: Record<FundsBy, string> = { type: "By type", house: "By fund house" };

/** What the mutual funds are worth and earned, and a column for each type or fund house, which filters them. */
export const FundBand: React.FC<{
  holdings: Holding[];
  /** Null until the funds are grouped, or when there is only one kind. */
  choice: FundChoice | null;
  loading: boolean;
  onBy: (by: FundsBy) => void;
  onChoose: (id: string) => void;
  /** Of all the funds; null when it isn't known. */
  xirr: Xirr | null;
  summary: components["schemas"]["HoldingsSummaryResponse"] | null;
  rate: string | null;
  privacy: boolean;
}> = ({ holdings, choice, loading, onBy, onChoose, xirr: allXirr, summary, rate, privacy }) => {
  const view = useCurrency();
  const box = useRef<HTMLElement>(null);
  const chosen = choice?.chosen ?? null;
  const shown = chosen ? chosen.rows.map((r) => r.holding) : holdings;
  const updated = useOldestDay(shown.map((h) => h.instrument_id));
  const totals = rowTotals(shown, view);
  const money = moneyIn(totals, privacy);
  const xirr = chosen ? chosen.xirr : allXirr;
  const all = rowTotals(holdings, { choice: "INR", usdRate: null }).netWorth;
  const name = chosen ? chosen.label : "All mutual funds";
  const column = choice?.inOthers ? OTHERS : (chosen?.id ?? null);
  const at = choice?.columns.findIndex((p) => p.id === column) ?? -1;
  const clear = () => {
    // The button goes away, so the keyboard returns to the column.
    box.current?.querySelector<HTMLElement>("[aria-pressed=true].v2-column")?.focus();
    onChoose(ALL_FUNDS);
  };
  const marked = chosen
    ? shown.filter((h) => hasQualityBadge(h.quality)).map((h) => ({ of: holdingName(h), quality: h.quality }))
    : [
        { of: "value", quality: summary?.market_value_quality },
        { of: "gain", quality: summary?.gain_quality },
        { of: "invested", quality: summary?.invested_quality },
      ];
  const notes = [
    { label: "Value and gain", note: "Value is at the latest NAV. Gain is on what you still hold." },
    xirr !== undefined && {
      label: "XIRR",
      note: `The yearly return on your money, sold funds included.${xirr && xirr.left_out_count > 0 ? ` It leaves out ${several(xirr.left_out_count, "fund")}.` : ""}`,
    },
    updated && { label: "Updated", note: updated },
    rate && { label: "Exchange rate", note: rate },
  ];
  return (
    <section ref={box} aria-label="Totals">
      <ViewCard
        name={name}
        title={
          <>
            <h2 className="min-w-0 text-lg font-semibold tracking-tight"><Dot colour={choice?.columns[at] && columnColour(choice.columns[at], at)} />{name}</h2>
            <OneMark subject={name} figures={marked} notes={notes} privacy={privacy} />
            {chosen && <Button size="sm" className="ml-auto" icon={<X aria-hidden />} onClick={clear}>Show all funds</Button>}
          </>
        }
        figures={[
          { name: "Invested", value: <Money value={totals.invested} {...money} /> },
          { name: "Value", value: <Money value={totals.netWorth} {...money} /> },
          {
            name: "Gain, not sold yet",
            value: <Money value={totals.gain} signed showArrow={totals.gainPct === null} {...money} />,
            beside: totals.gainPct !== null && <ReturnBadge kind="TWR" ratePct={String(totals.gainPct)} annualised={false} compact />,
          },
          ...(xirr === undefined ? [] : [{
            name: "XIRR",
            quiet: true,
            value: xirr ? <ReturnBadge kind="XIRR" ratePct={xirr.pct} annualised={xirr.annualised} compact /> : "—",
            note: xirr?.multi_root_warning && <span className="text-warning">More than one answer fits</span>,
          }]),
        ]}
        choices={choice && choice.options.length > 1 && (
          <Choice label="Show funds" value={choice.by} onChange={onBy} items={choice.options.map((by) => [by, NAMES[by]] as const)} />
        )}
      >
        {/* Keeps the page still while the funds are grouped. */}
        {!choice && loading && holdings.length > 1 && <div className="h-72" />}
        {choice && (
          <Columns
            label={`${NAMES[choice.by]}: show only one`}
            parts={choice.columns.map((part, i) => ({
              id: part.id,
              name: part.label,
              pct: part.value !== null && all ? (part.value / all) * 100 : null,
              amount: <PartValue holdings={part.rows.map((r) => r.holding)} privacy={privacy} />,
              colour: columnColour(part, i),
            }))}
            chosen={column}
            onChoose={(id) => onChoose(id ?? ALL_FUNDS)}
          />
        )}
        {choice?.inOthers && chosen && (
          <SegmentedControl
            label="In Others"
            size="sm"
            value={chosen.id}
            onValueChange={onChoose}
            items={[{ value: OTHERS, label: "All others" }, ...choice.others.map((p) => ({ value: p.id, label: p.label }))]}
          />
        )}
      </ViewCard>
    </section>
  );
};

const PartValue: React.FC<{ holdings: Holding[]; privacy: boolean }> = ({ holdings, privacy }) => {
  const totals = rowTotals(holdings, useCurrency());
  return <Money value={totals.netWorth} {...moneyIn(totals, privacy)} />;
};
