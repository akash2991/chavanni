import React from "react";
import { Money } from "../../components/money/Money";
import { SegmentedControl } from "../../components/ui";
import { useCurrency } from "../lib/currency";
import { chartSwatches } from "../../lib/overview";
import { ShareBar } from "./drawings";
import { FigureCard } from "./FigureCard";
import { ALL_FUNDS, rowTotals, type FundType, type Group, type Row } from "./holdingFigures";
import { moneyIn, TypeFigures } from "./HoldingsCards";

/** The types of fund held, each with how many. */
export const FundTypeChoice: React.FC<{
  types: FundType[];
  count: number;
  /** Gold and silver funds that are listed in another group. */
  elsewhere: number;
  value: string;
  onChange: (id: string) => void;
}> = ({ types, count, elsewhere, value, onChange }) => (
  <div className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1">
    <SegmentedControl
      label="Fund type"
      value={value}
      onValueChange={onChange}
      items={[{ id: ALL_FUNDS, label: "All", count }, ...types].map((t) => ({
        value: t.id,
        label: (
          <>
            {t.label} <span className="ml-1 font-normal text-ink-muted">{t.count}</span>
          </>
        ),
      }))}
    />
    {elsewhere > 0 && (
      <span className="text-sm text-ink-muted">
        {elsewhere === 1 ? "1 more fund is" : `${elsewhere} more funds are`} under Gold &amp; silver
      </span>
    )}
  </div>
);

/** What all the funds, or those of the chosen type, are worth and earned. A search doesn't change it. */
export const FundTypeCard: React.FC<{
  group: Group;
  rows: Row[];
  type: FundType | null;
  privacy: boolean;
}> = ({ group, rows, type, privacy }) => {
  const view = useCurrency();
  const holdings = (type ? rows.filter((r) => r.fundType?.id === type.id) : rows).map((r) => r.holding);
  const totals = rowTotals(holdings, view);
  const all = rowTotals(rows.map((r) => r.holding), view).netWorth;
  const share = type && totals.netWorth !== null && all ? (totals.netWorth / all) * 100 : null;
  const label = type ? type.label : `All ${group.label.toLowerCase()}`;
  return (
    <div className="max-w-md">
      <FigureCard
        label={label}
        figure={
          <div className="flex flex-wrap items-baseline justify-between gap-x-2 text-lg font-semibold">
            <Money value={totals.netWorth} {...moneyIn(totals, privacy)} />
            {type && (
              <span className="text-base tabular-nums text-ink-muted">
                {share === null ? "—" : `${share.toFixed(1)}%`}
                <span className="text-sm font-normal"> of {group.label.toLowerCase()}</span>
              </span>
            )}
          </div>
        }
      >
        {share !== null && <ShareBar pct={share} className={chartSwatches[0]} />}
        <TypeFigures
          totals={totals}
          xirr={type ? type.xirr : group.xirr}
          count={holdings.length}
          ageId={type ? `fund_type:${type.id}` : group.id}
          subject={label}
          privacy={privacy}
        />
      </FigureCard>
    </div>
  );
};
