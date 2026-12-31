import React, { useRef } from "react";
import { Money, ReturnBadge } from "../../components/money/Money";
import { Button, SegmentedControl } from "../../components/ui";
import { X } from "../../components/ui/icons";
import { hasQualityBadge } from "../../lib/quality";
import { useCurrency } from "../lib/currency";
import { holdingName } from "../lib/holdingName";
import { Columns } from "./Columns";
import { Fact } from "./FigureCard";
import { columnColour, OTHERS, type FundChoice, type FundPart, type FundsBy } from "./fundParts";
import { ALL_FUNDS, totalsFor, type Holding } from "./holdingFigures";
import { moneyIn } from "./HoldingsCards";
import { OneMark } from "./OneMark";
import { Choice, Dot, several, ViewCard } from "./stockMoney/StockView";
import { useOldestDay } from "./UpdatedOn";

const NAMES: Record<FundsBy, string> = { type: "By type", house: "By fund house" };

/** A column for each type or fund house, which filters the funds. The one chosen has its figures beside the switch. */
export const FundBand: React.FC<{
  holdings: Holding[];
  /** What all of them are worth, in rupees. */
  totalValue: number | null;
  /** Null until the funds are grouped, or when there is only one kind. */
  choice: FundChoice | null;
  loading: boolean;
  onBy: (by: FundsBy) => void;
  onChoose: (id: string) => void;
  privacy: boolean;
}> = ({ holdings, totalValue, choice, loading, onBy, onChoose, privacy }) => {
  const box = useRef<HTMLElement>(null);
  const chosen = choice?.chosen ?? null;
  const column = choice?.inOthers ? OTHERS : (chosen?.id ?? null);
  const at = choice?.columns.findIndex((p) => p.id === column) ?? -1;
  const clear = () => {
    // The button goes away, so the keyboard returns to the column.
    box.current?.querySelector<HTMLElement>("[aria-pressed=true].v2-column")?.focus();
    onChoose(ALL_FUNDS);
  };
  // One kind of fund has nothing to choose from.
  if (!choice && (!loading || holdings.length < 2)) return null;
  return (
    <section ref={box} aria-label="Mutual funds by type or fund house">
      <ViewCard name="Mutual funds by type or fund house">
        {/* The chosen one's figures go beside the switch where they fit on one line, else under the
            columns, so choosing one never moves them. */}
        <div className="@container">
          <div className="grid gap-x-6 gap-y-3 @min-[62rem]:grid-cols-[auto_minmax(0,1fr)]">
            <div className="flex items-center @min-[62rem]:min-h-12">
              {choice && choice.options.length > 1 && (
                <Choice label="Show funds" value={choice.by} onChange={onBy} items={choice.options.map((by) => [by, NAMES[by]] as const)} />
              )}
            </div>
            <div className="min-w-0 space-y-3 @min-[62rem]:col-span-2">
              {/* Keeps the page still while the funds are grouped. */}
              {!choice && <div className="h-72" />}
              {choice && (
                <Columns
                  label={`${NAMES[choice.by]}: show only one`}
                  parts={choice.columns.map((part, i) => ({
                    id: part.id,
                    name: part.label,
                    pct: part.value !== null && totalValue ? (part.value / totalValue) * 100 : null,
                    amount: <PartValue part={part} privacy={privacy} />,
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
            </div>
            {choice && chosen && (
              <div className="min-w-0 @min-[62rem]:col-start-2 @min-[62rem]:row-start-1 @min-[62rem]:self-center @min-[62rem]:justify-self-end">
                <Chosen part={chosen} colour={choice.columns[at] && columnColour(choice.columns[at], at)} privacy={privacy} onClear={clear} />
              </div>
            )}
          </div>
        </div>
      </ViewCard>
    </section>
  );
};

/** The chosen type's or fund house's own figures. */
const Chosen: React.FC<{ part: NonNullable<FundChoice["chosen"]>; colour?: string; privacy: boolean; onClear: () => void }> = ({
  part, colour, privacy, onClear,
}) => {
  const holdings = part.rows.map((r) => r.holding);
  const totals = totalsFor(holdings, useCurrency(), part.totals);
  const money = moneyIn(totals, privacy);
  const { xirr } = part;
  const updated = useOldestDay(holdings.map((h) => h.instrument_id));
  const marked = holdings
    .filter((h) => hasQualityBadge(h.quality))
    .map((h) => ({ of: holdingName(h), quality: h.quality }));
  return (
    <div className="flex min-w-0 flex-wrap items-center gap-x-6 gap-y-1">
      <h2 className="flex items-center gap-x-1.5 text-md font-semibold">
        <span><Dot colour={colour} />{part.label}</span>
        <OneMark
          subject={part.label}
          figures={marked}
          notes={[
            xirr != null && xirr.left_out_count > 0 && { label: "XIRR", note: `It leaves out ${several(xirr.left_out_count, "fund")}.` },
            updated && { label: "Updated", note: updated },
          ]}
          privacy={privacy}
        />
      </h2>
      <dl className="flex flex-wrap gap-x-6 gap-y-1 text-base font-semibold">
        <Fact name="Invested"><Money value={totals.invested} {...money} /></Fact>
        <Fact name="Value"><Money value={totals.netWorth} {...money} /></Fact>
        <Fact name="Gain"><Money value={totals.gain} pct={totals.gainPct} signed showArrow {...money} /></Fact>
        {xirr !== undefined && (
          <Fact name="XIRR">
            {xirr ? <ReturnBadge kind="XIRR" ratePct={xirr.pct} annualised={xirr.annualised} compact /> : "—"}
            {xirr?.multi_root_warning && <span className="block text-sm font-normal text-warning">More than one answer fits</span>}
          </Fact>
        )}
      </dl>
      <Button size="sm" icon={<X aria-hidden />} onClick={onClear}>Show all funds</Button>
    </div>
  );
};

const PartValue: React.FC<{ part: FundPart; privacy: boolean }> = ({ part, privacy }) => {
  const totals = totalsFor(part.rows.map((r) => r.holding), useCurrency(), part.totals);
  return <Money value={totals.netWorth} {...moneyIn(totals, privacy)} />;
};
