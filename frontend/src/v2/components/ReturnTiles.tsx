import React from "react";
import type { components } from "../../api/schema";
import { Figure } from "./FigureCard";
import { ShortMoney } from "./money/ShortMoney";
import { rangeText } from "./PanelRange";
import { beforeCharges, RealizedMoney } from "./RealizedMoney";
import { SplitParts } from "./SplitParts";

type ContributionsResponse = components["schemas"]["ContributionsResponse"];
type RealizedProfitResponse = components["schemas"]["RealizedProfitResponse"];

export const SoldTile: React.FC<{ data: RealizedProfitResponse; privacy: boolean }> = ({ data, privacy }) => {
  const row = data.total?.row;
  if (!row) {
    return (
      <p className="text-sm text-ink-muted">
        {data.range.data_from === null
          ? "Nothing sold or paid out yet under this filter."
          : `Nothing sold or paid out: ${rangeText(data.range)}`}
      </p>
    );
  }
  const { unknown_count: unknown, before_charges_count, sale_count } = row.lifetime.inr;
  const charges = beforeCharges(before_charges_count, sale_count);
  return (
    <>
      <Figure>
        <RealizedMoney period={row.lifetime} currency={row.native_currency} privacy={privacy} short />
      </Figure>
      <p className="text-sm text-ink-muted">{rangeText(data.range)}</p>
      <p className="text-sm text-ink-muted">Sales, dividends and interest, before tax{charges && ` and ${charges}`}</p>
      {unknown > 0 && (
        <p className="text-sm text-warning">
          {unknown === 1 ? "1 entry is" : `${unknown} entries are`} left out, in full or in part: a cost,
          price or exchange rate isn&apos;t known.
        </p>
      )}
    </>
  );
};

export const PutInTile: React.FC<{ data: ContributionsResponse; privacy: boolean }> = ({ data, privacy }) => {
  const { split, us_purchases_without_deposits: withoutDeposits } = data.total;
  const counted = [
    data.mutual_funds && "mutual fund purchases",
    data.us_deposits && "US bank deposits",
  ].filter(Boolean);
  return (
    <>
      {split && (
        <>
          <Figure>
            <ShortMoney reach value={split.total} privacy={privacy} />
          </Figure>
          <SplitParts money={data.total} privacy={privacy} />
          <p className="text-sm text-ink-muted">{rangeText(data.range)}</p>
          <p className="text-sm text-ink-muted">Only {counted.join(" and ")}, also for units since sold</p>
          {split.unknown_count > 0 && (
            <p className="text-sm text-warning">
              {split.unknown_count === 1 ? "1 payment has" : `${split.unknown_count} payments have`} no
              known amount and {split.unknown_count === 1 ? "is" : "are"} left out.
            </p>
          )}
        </>
      )}
      {!split && data.us_deposits_errors.length > 0 && (
        <>
          <Figure>
            <ShortMoney value={null} privacy={privacy} />
          </Figure>
          <p className="text-sm text-error">
            The total isn&apos;t known: the saved list of US deposits has a problem.
          </p>
        </>
      )}
      {!split && data.us_deposits_errors.length === 0 && (
        <p className="text-sm text-ink-muted">
          No mutual fund purchases or US bank deposits
          {data.range.data_from === null ? " under this filter" : `: ${rangeText(data.range)}`}. Other
          purchases aren&apos;t counted here.
        </p>
      )}
      {withoutDeposits.length > 0 && (
        <p className="text-sm text-warning">
          US purchases aren&apos;t included for {withoutDeposits.join(", ")}: no bank deposits are saved.
        </p>
      )}
    </>
  );
};
